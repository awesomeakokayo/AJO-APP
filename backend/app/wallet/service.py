"""Wallet domain service: lifecycle, money movement, holds, settlements.

Everything that moves money flows through this layer and through the ledger
engine (app.wallet.ledger). Rules enforced here:

    * balances are never stored or mutated directly — they are derived from
      the ledger (app.wallet.balances)
    * no user wallet may go below its available balance (ledger - holds);
      funds checks run under SELECT ... FOR UPDATE on the affected ledger
      accounts so concurrent commands cannot overspend
    * multi-account commands lock accounts in sorted id order (no deadlocks)
    * administrative adjustments are compensating ledger transactions with a
      mandatory reason, audit row and outbox event — never a balance write
    * state changes publish events in the same transaction (app.wallet.events)

All commands only stage rows; the caller commits via get_session.
"""

from datetime import datetime, timezone
from uuid import UUID

from sqlalchemy.ext.asyncio import AsyncSession

from app.wallet import balances
from app.wallet.constants import (
    ACCOUNT_AJO_PLATFORM,
    ACCOUNT_PENDING_SETTLEMENT,
    ACCOUNT_SUSPENSE,
    ACCOUNT_USER_WALLET,
    HOLD_ACTIVE,
    HOLD_CANCELLED,
    HOLD_CAPTURED,
    HOLD_EXPIRED,
    HOLD_MAX_LIFETIME,
    HOLD_RELEASED,
    SETTLEMENT_FAILED,
    SETTLEMENT_PENDING,
    SETTLEMENT_PROVIDER_INTERNAL,
    SETTLEMENT_REVERSED,
    SETTLEMENT_SETTLED,
    TXN_ADJUSTMENT,
    TXN_HOLD_CAPTURE,
    TXN_INTERNAL_TRANSFER,
    TXN_SETTLEMENT,
    TXN_WALLET_CREDIT,
    TXN_WALLET_DEBIT,
    WALLET_LOCK_TRANSITIONS,
    WALLET_STATUS_ACTIVE,
)
from app.wallet import events as wallet_events
from app.wallet.exceptions import (
    AdministrativeReasonRequired,
    CurrencyMismatch,
    DuplicateHoldReference,
    DuplicateSettlementReference,
    HoldNotFound,
    IllegalHoldTransition,
    IllegalSettlementTransition,
    InsufficientFunds,
    LedgerAccountNotFound,
    SettlementNotFound,
    TransactionNotFound,
    UnauthorizedAdministrativeAction,
    WalletLockedError,
    WalletNotFound,
)
from app.wallet import ledger as engine
from app.wallet.models import Hold, LedgerAccount, Settlement, Wallet
from app.wallet.repository import (
    get_default_wallet,
    get_or_create_system_account,
    get_hold,
    get_hold_by_reference,
    get_settlement,
    get_settlement_by_reference,
    get_user_account,
    get_wallet,
    lock_account,
    record_wallet_audit,
    require_active_wallet,
)

# --------------------------------------------------------------------- wallets


async def create_wallet(
    session: AsyncSession,
    user_id: UUID,
    *,
    currency: str = "NGN",
    metadata: dict | None = None,
    correlation_id: str | None = None,
) -> tuple[Wallet, bool]:
    """Create a wallet (+ its user_wallet ledger account) for a user/currency.

    Idempotent: returns (existing_wallet, False) if the wallet already exists.
    """
    existing = await get_default_wallet(session, user_id, currency)
    if existing is not None:
        return existing, False

    wallet = Wallet(
        user_id=user_id, currency=currency, status=WALLET_STATUS_ACTIVE, metadata_=metadata or {}
    )
    session.add(wallet)
    await session.flush()

    account = LedgerAccount(
        wallet_id=wallet.id, account_type=ACCOUNT_USER_WALLET, currency=currency, status="active"
    )
    session.add(account)
    await session.flush()

    await record_wallet_audit(
        session,
        wallet_id=wallet.id,
        transaction_id=None,
        actor_user_id=user_id,
        action="wallet.created",
        entity_type="wallet",
        entity_id=wallet.id,
        correlation_id=correlation_id,
    )
    await wallet_events.publish_wallet_event(
        session,
        wallet_events.EVENT_WALLET_CREATED,
        user_id=user_id,
        actor="user",
        correlation_id=correlation_id,
        payload={"wallet_id": str(wallet.id), "currency": currency},
    )
    return wallet, True


async def _transition_wallet_status(
    session: AsyncSession,
    wallet: Wallet,
    target: str,
    *,
    actor_user_id: UUID,
    reason: str,
    correlation_id: str | None = None,
    action: str,
    event_type: str,
) -> None:
    allowed = WALLET_LOCK_TRANSITIONS.get(wallet.status, set())
    if target not in allowed:
        raise WalletLockedError(detail=f"Wallet cannot move from {wallet.status} to {target}")
    wallet.status = target
    session.add(wallet)
    await record_wallet_audit(
        session,
        wallet_id=wallet.id,
        transaction_id=None,
        actor_user_id=actor_user_id,
        action=action,
        entity_type="wallet",
        entity_id=wallet.id,
        reason=reason,
        correlation_id=correlation_id,
    )
    await wallet_events.publish_wallet_event(
        session,
        event_type,
        user_id=wallet.user_id,
        actor="admin",
        reason=reason,
        correlation_id=correlation_id,
        payload={"wallet_id": str(wallet.id), "status": target},
    )


async def freeze_wallet(
    session: AsyncSession,
    wallet_id: UUID,
    *,
    actor_user_id: UUID,
    reason: str,
    correlation_id: str | None = None,
) -> Wallet:
    if not (reason or "").strip():
        raise AdministrativeReasonRequired()
    wallet = await get_wallet(session, wallet_id)
    if wallet is None:
        raise WalletNotFound()
    await _transition_wallet_status(
        session,
        wallet,
        "frozen",
        actor_user_id=actor_user_id,
        reason=reason,
        correlation_id=correlation_id,
        action="wallet.frozen",
        event_type=wallet_events.EVENT_WALLET_LOCKED,
    )
    return wallet


async def suspend_wallet(
    session: AsyncSession,
    wallet_id: UUID,
    *,
    actor_user_id: UUID,
    reason: str,
    correlation_id: str | None = None,
) -> Wallet:
    if not (reason or "").strip():
        raise AdministrativeReasonRequired()
    wallet = await get_wallet(session, wallet_id)
    if wallet is None:
        raise WalletNotFound()
    await _transition_wallet_status(
        session,
        wallet,
        "suspended",
        actor_user_id=actor_user_id,
        reason=reason,
        correlation_id=correlation_id,
        action="wallet.suspended",
        event_type=wallet_events.EVENT_WALLET_LOCKED,
    )
    return wallet


async def restore_wallet(
    session: AsyncSession,
    wallet_id: UUID,
    *,
    actor_user_id: UUID,
    reason: str,
    correlation_id: str | None = None,
) -> Wallet:
    """Return a frozen/suspended wallet to active."""
    if not (reason or "").strip():
        raise AdministrativeReasonRequired()
    wallet = await get_wallet(session, wallet_id)
    if wallet is None:
        raise WalletNotFound()
    await _transition_wallet_status(
        session,
        wallet,
        WALLET_STATUS_ACTIVE,
        actor_user_id=actor_user_id,
        reason=reason,
        correlation_id=correlation_id,
        action="wallet.restored",
        event_type=wallet_events.EVENT_WALLET_UNLOCKED,
    )
    return wallet


async def close_wallet(
    session: AsyncSession,
    wallet_id: UUID,
    *,
    actor_user_id: UUID,
    reason: str,
    correlation_id: str | None = None,
) -> Wallet:
    if not (reason or "").strip():
        raise AdministrativeReasonRequired()
    wallet = await get_wallet(session, wallet_id)
    if wallet is None:
        raise WalletNotFound()
    await _transition_wallet_status(
        session,
        wallet,
        "closed",
        actor_user_id=actor_user_id,
        reason=reason,
        correlation_id=correlation_id,
        action="wallet.closed",
        event_type=wallet_events.EVENT_WALLET_CLOSED,
    )
    return wallet


# ----------------------------------------------------------- money movement


async def credit_wallet(
    session: AsyncSession,
    *,
    user_id: UUID,
    amount_kobo: int,
    currency: str = "NGN",
    reference_type: str | None = None,
    reference_id: UUID | None = None,
    description: str | None = None,
    correlation_id: str | None = None,
    idempotency_key: str | None = None,
    created_by: UUID | None = None,
    metadata: dict | None = None,
):
    """Credit a user wallet from the platform funding account.

    Entry pair: DEBIT ajo_platform / CREDIT user_wallet. The platform account
    may run negative (operator book); user accounts never go negative.
    """
    wallet = await require_active_wallet_for_user(session, user_id, currency)
    account = await lock_account(session, (await _user_account(session, wallet.id)).id)
    funding = await get_or_create_system_account(session, ACCOUNT_AJO_PLATFORM, currency)

    txn, created = await engine.post_transaction(
        session,
        transaction_type=TXN_WALLET_CREDIT,
        currency=currency,
        entries=[
            engine.PostingEntry(funding.id, "debit", amount_kobo, description=description),
            engine.PostingEntry(account.id, "credit", amount_kobo, description=description),
        ],
        idempotency_key=idempotency_key,
        reference_type=reference_type,
        reference_id=reference_id,
        description=description,
        created_by=created_by,
        correlation_id=correlation_id,
        metadata=metadata,
    )
    if created:
        await _publish_movement_events(
            session,
            wallet=wallet,
            txn_id=txn.id,
            amount_kobo=amount_kobo,
            currency=currency,
            correlation_id=correlation_id,
            credited=True,
            reference_type=reference_type,
            reference_id=reference_id,
        )
    return txn, created


async def debit_wallet(
    session: AsyncSession,
    *,
    user_id: UUID,
    amount_kobo: int,
    currency: str = "NGN",
    reference_type: str | None = None,
    reference_id: UUID | None = None,
    description: str | None = None,
    correlation_id: str | None = None,
    idempotency_key: str | None = None,
    created_by: UUID | None = None,
    metadata: dict | None = None,
):
    """Debit a user wallet back to the platform account.

    Entry pair: DEBIT user_wallet / CREDIT ajo_platform. The user account may
    never go negative: the available balance (ledger - holds) must cover the
    amount, checked under a row lock.
    """
    wallet = await require_active_wallet_for_user(session, user_id, currency)
    account = await lock_account(session, (await _user_account(session, wallet.id)).id)
    await _require_available(session, account, amount_kobo)
    sink = await get_or_create_system_account(session, ACCOUNT_AJO_PLATFORM, currency)

    txn, created = await engine.post_transaction(
        session,
        transaction_type=TXN_WALLET_DEBIT,
        currency=currency,
        entries=[
            engine.PostingEntry(account.id, "debit", amount_kobo, description=description),
            engine.PostingEntry(sink.id, "credit", amount_kobo, description=description),
        ],
        idempotency_key=idempotency_key,
        reference_type=reference_type,
        reference_id=reference_id,
        description=description,
        created_by=created_by,
        correlation_id=correlation_id,
        metadata=metadata,
    )
    if created:
        await _publish_movement_events(
            session,
            wallet=wallet,
            txn_id=txn.id,
            amount_kobo=amount_kobo,
            currency=currency,
            correlation_id=correlation_id,
            credited=False,
            reference_type=reference_type,
            reference_id=reference_id,
        )
    return txn, created


async def transfer_wallet(
    session: AsyncSession,
    *,
    from_user_id: UUID,
    to_user_id: UUID,
    amount_kobo: int,
    currency: str = "NGN",
    description: str | None = None,
    correlation_id: str | None = None,
    idempotency_key: str | None = None,
    created_by: UUID | None = None,
    metadata: dict | None = None,
):
    """Move funds between two users' wallets (internal transfer).

    Both user accounts are locked in sorted id order to avoid deadlocks; the
    source must have enough available balance.
    """
    source_wallet = await require_active_wallet_for_user(session, from_user_id, currency)
    dest_wallet = await require_active_wallet_for_user(session, to_user_id, currency)
    source_account = await _user_account(session, source_wallet.id)
    dest_account = await _user_account(session, dest_wallet.id)

    locked: dict[UUID, LedgerAccount] = {}
    for account_id in sorted((source_account.id, dest_account.id)):
        locked[account_id] = await lock_account(session, account_id)
    await _require_available(session, locked[source_account.id], amount_kobo)

    txn, created = await engine.post_transaction(
        session,
        transaction_type=TXN_INTERNAL_TRANSFER,
        currency=currency,
        entries=[
            engine.PostingEntry(source_account.id, "debit", amount_kobo, description=description),
            engine.PostingEntry(dest_account.id, "credit", amount_kobo, description=description),
        ],
        idempotency_key=idempotency_key,
        description=description,
        created_by=created_by,
        correlation_id=correlation_id,
        metadata=metadata,
    )
    if created:
        await _publish_movement_events(
            session,
            wallet=source_wallet,
            txn_id=txn.id,
            amount_kobo=amount_kobo,
            currency=currency,
            correlation_id=correlation_id,
            credited=False,
        )
        await _publish_movement_events(
            session,
            wallet=dest_wallet,
            txn_id=txn.id,
            amount_kobo=amount_kobo,
            currency=currency,
            correlation_id=correlation_id,
            credited=True,
        )
    return txn, created


async def admin_adjust_wallet(
    session: AsyncSession,
    *,
    user_id: UUID,
    amount_kobo: int,
    currency: str = "NGN",
    reason: str,
    actor_user_id: UUID,
    correlation_id: str | None = None,
    reference_type: str | None = None,
    reference_id: UUID | None = None,
    metadata: dict | None = None,
):
    """Authorized compensating adjustment: NEVER a direct balance write.

    amount_kobo is signed (negative = funds leave the user wallet). The
    counterweight posts to the suspense account so the ledger stays balanced
    and the intervention is fully traceable (audit row + outbox event).
    """
    if actor_user_id is None:
        raise UnauthorizedAdministrativeAction()
    if not (reason or "").strip():
        raise AdministrativeReasonRequired()

    wallet = await require_active_wallet_for_user(session, user_id, currency)
    account = await lock_account(session, (await _user_account(session, wallet.id)).id)
    suspense = await get_or_create_system_account(session, ACCOUNT_SUSPENSE, currency)

    amount = abs(amount_kobo)
    if amount_kobo < 0:
        await _require_available(session, account, amount)
        entries = [
            engine.PostingEntry(
                account.id, "debit", amount, description=f"Admin adjustment: {reason}"
            ),
            engine.PostingEntry(
                suspense.id, "credit", amount, description=f"Admin adjustment: {reason}"
            ),
        ]
        credited = False
    else:
        entries = [
            engine.PostingEntry(
                suspense.id, "debit", amount, description=f"Admin adjustment: {reason}"
            ),
            engine.PostingEntry(
                account.id, "credit", amount, description=f"Admin adjustment: {reason}"
            ),
        ]
        credited = True

    txn, created = await engine.post_transaction(
        session,
        transaction_type=TXN_ADJUSTMENT,
        currency=currency,
        entries=entries,
        reference_type=reference_type,
        reference_id=reference_id,
        description=f"Admin adjustment: {reason}",
        created_by=actor_user_id,
        correlation_id=correlation_id,
        metadata={**(metadata or {}), "reason": reason, "signed_amount_kobo": amount_kobo},
    )
    if created:
        await record_wallet_audit(
            session,
            wallet_id=wallet.id,
            transaction_id=txn.id,
            actor_user_id=actor_user_id,
            action="wallet.adjustment",
            entity_type="transaction",
            entity_id=txn.id,
            reason=reason,
            correlation_id=correlation_id,
        )
        await _publish_movement_events(
            session,
            wallet=wallet,
            txn_id=txn.id,
            amount_kobo=amount,
            currency=currency,
            correlation_id=correlation_id,
            credited=credited,
            reference_type=reference_type,
            reference_id=reference_id,
        )
    return txn, created


# --------------------------------------------------------------------- holds


async def create_hold(
    session: AsyncSession,
    *,
    wallet_id: UUID,
    amount_kobo: int,
    reason: str | None = None,
    reference_type: str | None = None,
    reference_id: UUID | None = None,
    expires_at: datetime | None = None,
    correlation_id: str | None = None,
    created_by: UUID | None = None,
    metadata: dict | None = None,
) -> Hold:
    """Encumber funds: no ledger movement, available balance shrinks.

    Defaults to HOLD_MAX_LIFETIME expiry when none is provided. A hold may be
    created per (reference_type, reference_id) exactly once.
    """
    wallet = await require_active_wallet(session, wallet_id)
    account = await lock_account(session, (await _user_account(session, wallet.id)).id)
    await _require_available(session, account, amount_kobo)

    if reference_type is not None and reference_id is not None:
        existing = await get_hold_by_reference(session, reference_type, reference_id)
        if existing is not None:
            raise DuplicateHoldReference()

    expires = expires_at or (datetime.now(timezone.utc) + HOLD_MAX_LIFETIME)
    hold = Hold(
        wallet_id=wallet.id,
        ledger_account_id=account.id,
        amount=amount_kobo,
        currency=wallet.currency,
        status=HOLD_ACTIVE,
        reason=reason,
        reference_type=reference_type,
        reference_id=reference_id,
        expires_at=expires,
        metadata_=metadata or {},
    )
    session.add(hold)
    await session.flush()

    await record_wallet_audit(
        session,
        wallet_id=wallet.id,
        transaction_id=None,
        actor_user_id=created_by,
        action="hold.created",
        entity_type="hold",
        entity_id=hold.id,
        reason=reason,
        correlation_id=correlation_id,
    )
    await wallet_events.publish_wallet_event(
        session,
        wallet_events.EVENT_FUNDS_HELD,
        user_id=wallet.user_id,
        correlation_id=correlation_id,
        payload={
            "hold_id": str(hold.id),
            "amount_kobo": amount_kobo,
            "currency": wallet.currency,
            "expires_at": expires.isoformat(),
        },
    )
    return hold


async def capture_hold(
    session: AsyncSession,
    *,
    hold_id: UUID,
    destination_account_id: UUID,
    correlation_id: str | None = None,
    created_by: UUID | None = None,
    metadata: dict | None = None,
):
    """Convert an active hold into a real balanced ledger movement.

    The destination (e.g. circle escrow, payout account) receives the credit;
    the user wallet takes the debit. The capture may not push available
    balance negative: ledger balance must still cover the amount after the
    hold releases.
    """
    hold = await get_hold(session, hold_id)
    if hold is None:
        raise HoldNotFound()
    if hold.status != HOLD_ACTIVE:
        raise IllegalHoldTransition(hold.status, HOLD_CAPTURED)
    wallet = await require_active_wallet(session, hold.wallet_id)
    user_account = await _user_account(session, wallet.id)
    locked: dict[UUID, LedgerAccount] = {}
    for account_id in sorted((user_account.id, destination_account_id)):
        locked[account_id] = await lock_account(session, account_id)
    user_account = locked[user_account.id]
    destination = locked.get(destination_account_id)
    if destination is None:
        raise LedgerAccountNotFound()
    if destination.currency != hold.currency:
        raise CurrencyMismatch(
            detail=f"Destination account is {destination.currency}, hold is {hold.currency}"
        )
    if destination.status != "active":
        from app.wallet.exceptions import WalletAccountClosed

        raise WalletAccountClosed()

    await _require_available(session, user_account, hold.amount, held_reduction=hold.amount)

    txn, created = await engine.post_transaction(
        session,
        transaction_type=TXN_HOLD_CAPTURE,
        currency=hold.currency,
        entries=[
            engine.PostingEntry(user_account.id, "debit", hold.amount, description=hold.reason),
            engine.PostingEntry(destination.id, "credit", hold.amount, description=hold.reason),
        ],
        reference_type=hold.reference_type,
        reference_id=hold.reference_id,
        description=hold.reason,
        created_by=created_by,
        correlation_id=correlation_id,
        metadata={**(metadata or {}), "hold_id": str(hold.id)},
    )
    hold.status = HOLD_CAPTURED
    hold.captured_at = datetime.now(timezone.utc)
    session.add(hold)
    if created:
        await record_wallet_audit(
            session,
            wallet_id=wallet.id,
            transaction_id=txn.id,
            actor_user_id=created_by,
            action="hold.captured",
            entity_type="hold",
            entity_id=hold.id,
            correlation_id=correlation_id,
        )
        await _publish_movement_events(
            session,
            wallet=wallet,
            txn_id=txn.id,
            amount_kobo=hold.amount,
            currency=hold.currency,
            correlation_id=correlation_id,
            credited=False,
            reference_type=hold.reference_type,
            reference_id=hold.reference_id,
        )
        await wallet_events.publish_wallet_event(
            session,
            wallet_events.EVENT_HOLD_CAPTURED,
            user_id=wallet.user_id,
            correlation_id=correlation_id,
            payload={
                "hold_id": str(hold.id),
                "amount_kobo": hold.amount,
                "destination_account_id": str(destination.id),
                "transaction_id": str(txn.id),
            },
        )
    return txn, created, hold


async def release_hold(
    session: AsyncSession,
    hold_id: UUID,
    *,
    correlation_id: str | None = None,
    actor_user_id: UUID | None = None,
) -> Hold:
    """Free the encumbrance without moving money."""
    hold = await _require_active_hold(session, hold_id, HOLD_RELEASED)
    hold.status = HOLD_RELEASED
    hold.released_at = datetime.now(timezone.utc)
    session.add(hold)
    await _finalize_hold_event(session, hold, wallet_events.EVENT_HOLD_RELEASED, correlation_id)
    return hold


async def expire_hold(
    session: AsyncSession,
    hold_id: UUID,
    *,
    correlation_id: str | None = None,
) -> Hold:
    hold = await _require_active_hold(session, hold_id, HOLD_EXPIRED)
    hold.status = HOLD_EXPIRED
    hold.expired_at = datetime.now(timezone.utc)
    session.add(hold)
    await _finalize_hold_event(session, hold, wallet_events.EVENT_HOLD_EXPIRED, correlation_id)
    return hold


async def cancel_hold(
    session: AsyncSession,
    hold_id: UUID,
    *,
    correlation_id: str | None = None,
    actor_user_id: UUID | None = None,
) -> Hold:
    hold = await _require_active_hold(session, hold_id, HOLD_CANCELLED)
    hold.status = HOLD_CANCELLED
    hold.cancelled_at = datetime.now(timezone.utc)
    session.add(hold)
    await _finalize_hold_event(session, hold, wallet_events.EVENT_HOLD_CANCELLED, correlation_id)
    return hold


async def expire_stale_holds(session: AsyncSession, now: datetime | None = None) -> int:
    """Expire every active hold past its expires_at (scheduler hook)."""
    from app.wallet.repository import list_expired_holds

    now = now or datetime.now(timezone.utc)
    count = 0
    for hold in await list_expired_holds(session, now):
        hold.status = HOLD_EXPIRED
        hold.expired_at = now
        session.add(hold)
        await wallet_events.publish_wallet_event(
            session,
            wallet_events.EVENT_HOLD_EXPIRED,
            user_id=None,
            correlation_id=None,
            payload={"hold_id": str(hold.id), "amount_kobo": hold.amount},
        )
        count += 1
    return count


# -------------------------------------------------------------- settlements


async def create_settlement(
    session: AsyncSession,
    *,
    wallet_id: UUID,
    amount_kobo: int,
    reference_type: str | None = None,
    reference_id: UUID | None = None,
    description: str | None = None,
    correlation_id: str | None = None,
    created_by: UUID | None = None,
    metadata: dict | None = None,
    provider: str = SETTLEMENT_PROVIDER_INTERNAL,
) -> Settlement:
    """Record payout intent (PENDING); funds move at settle time."""
    wallet = await get_wallet(session, wallet_id)
    if wallet is None:
        raise WalletNotFound()

    if reference_type is not None and reference_id is not None:
        existing = await get_settlement_by_reference(session, reference_type, reference_id)
        if existing is not None:
            raise DuplicateSettlementReference()

    settlement = Settlement(
        wallet_id=wallet.id,
        currency=wallet.currency,
        amount=amount_kobo,
        status=SETTLEMENT_PENDING,
        provider=provider,
        reference_type=reference_type,
        reference_id=reference_id,
        metadata_=metadata or {},
    )
    session.add(settlement)
    await session.flush()

    await record_wallet_audit(
        session,
        wallet_id=wallet.id,
        transaction_id=None,
        actor_user_id=created_by,
        action="settlement.created",
        entity_type="settlement",
        entity_id=settlement.id,
        correlation_id=correlation_id,
    )
    await wallet_events.publish_wallet_event(
        session,
        wallet_events.EVENT_SETTLEMENT_CREATED,
        user_id=wallet.user_id,
        correlation_id=correlation_id,
        payload={
            "settlement_id": str(settlement.id),
            "amount_kobo": amount_kobo,
            "currency": wallet.currency,
        },
    )
    return settlement


async def settle_settlement(
    session: AsyncSession,
    settlement_id: UUID,
    *,
    correlation_id: str | None = None,
    created_by: UUID | None = None,
):
    """Move funds out of the user wallet into the pending-settlement pool."""
    settlement = await get_settlement(session, settlement_id)
    if settlement is None:
        raise SettlementNotFound()
    if settlement.status != SETTLEMENT_PENDING:
        raise IllegalSettlementTransition(settlement.status, SETTLEMENT_SETTLED)

    wallet = await require_active_wallet(session, settlement.wallet_id)
    user_account = await lock_account(session, (await _user_account(session, wallet.id)).id)
    await _require_available(session, user_account, settlement.amount)
    pool = await get_or_create_system_account(
        session, ACCOUNT_PENDING_SETTLEMENT, settlement.currency
    )

    txn, created = await engine.post_transaction(
        session,
        transaction_type=TXN_SETTLEMENT,
        currency=settlement.currency,
        entries=[
            engine.PostingEntry(
                user_account.id, "debit", settlement.amount, description="Settlement"
            ),
            engine.PostingEntry(pool.id, "credit", settlement.amount, description="Settlement"),
        ],
        reference_type=settlement.reference_type,
        reference_id=settlement.reference_id,
        description=f"Settlement {settlement.id}",
        created_by=created_by,
        correlation_id=correlation_id,
        metadata={"settlement_id": str(settlement.id)},
    )
    settlement.status = SETTLEMENT_SETTLED
    settlement.settled_at = datetime.now(timezone.utc)
    settlement.transaction_id = txn.id
    session.add(settlement)
    if created:
        await record_wallet_audit(
            session,
            wallet_id=wallet.id,
            transaction_id=txn.id,
            actor_user_id=created_by,
            action="settlement.settled",
            entity_type="settlement",
            entity_id=settlement.id,
            correlation_id=correlation_id,
        )
        await _publish_movement_events(
            session,
            wallet=wallet,
            txn_id=txn.id,
            amount_kobo=settlement.amount,
            currency=settlement.currency,
            correlation_id=correlation_id,
            credited=False,
            reference_type=settlement.reference_type,
            reference_id=settlement.reference_id,
        )
        await wallet_events.publish_wallet_event(
            session,
            wallet_events.EVENT_SETTLEMENT_COMPLETED,
            user_id=wallet.user_id,
            correlation_id=correlation_id,
            payload={
                "settlement_id": str(settlement.id),
                "amount_kobo": settlement.amount,
                "transaction_id": str(txn.id),
            },
        )
    return txn, created, settlement


async def fail_settlement(
    session: AsyncSession,
    settlement_id: UUID,
    *,
    reason: str,
    correlation_id: str | None = None,
) -> Settlement:
    settlement = await get_settlement(session, settlement_id)
    if settlement is None:
        raise SettlementNotFound()
    if settlement.status != SETTLEMENT_PENDING:
        raise IllegalSettlementTransition(settlement.status, SETTLEMENT_FAILED)
    settlement.status = SETTLEMENT_FAILED
    settlement.failed_at = datetime.now(timezone.utc)
    session.add(settlement)
    await wallet_events.publish_wallet_event(
        session,
        wallet_events.EVENT_SETTLEMENT_FAILED,
        user_id=None,
        reason=reason,
        correlation_id=correlation_id,
        payload={"settlement_id": str(settlement.id), "amount_kobo": settlement.amount},
    )
    return settlement


async def reverse_settlement(
    session: AsyncSession,
    settlement_id: UUID,
    *,
    reason: str,
    correlation_id: str | None = None,
    created_by: UUID | None = None,
):
    """Reverse a settled payout: compensating ledger transaction restores funds."""
    settlement = await get_settlement(session, settlement_id)
    if settlement is None:
        raise SettlementNotFound()
    if settlement.status != SETTLEMENT_SETTLED:
        raise IllegalSettlementTransition(settlement.status, SETTLEMENT_REVERSED)

    reversal = await engine.reverse_transaction(
        session,
        settlement.transaction_id,
        reason=reason,
        created_by=created_by,
        correlation_id=correlation_id,
        metadata={"settlement_id": str(settlement.id)},
    )
    settlement.status = SETTLEMENT_REVERSED
    settlement.reversed_at = datetime.now(timezone.utc)
    session.add(settlement)

    wallet = await get_wallet(session, settlement.wallet_id)
    await record_wallet_audit(
        session,
        wallet_id=wallet.id if wallet else None,
        transaction_id=reversal.id,
        actor_user_id=created_by,
        action="settlement.reversed",
        entity_type="settlement",
        entity_id=settlement.id,
        reason=reason,
        correlation_id=correlation_id,
    )
    if wallet is not None:
        await wallet_events.publish_wallet_event(
            session,
            wallet_events.EVENT_SETTLEMENT_REVERSED,
            user_id=wallet.user_id,
            reason=reason,
            correlation_id=correlation_id,
            payload={
                "settlement_id": str(settlement.id),
                "amount_kobo": settlement.amount,
                "transaction_id": str(reversal.id),
            },
        )
    return reversal, settlement


# ----------------------------------------------------------- reversal (admin)


async def reverse_transaction(
    session: AsyncSession,
    transaction_id: UUID,
    *,
    reason: str,
    correlation_id: str | None = None,
    created_by: UUID | None = None,
):
    """Compensate a posted transaction; the original row is preserved."""
    from sqlalchemy import select

    from app.wallet.models import LedgerAccount as _LA, LedgerEntry
    from app.wallet.repository import get_transaction

    txn = await get_transaction(session, transaction_id)
    if txn is None:
        raise TransactionNotFound()

    reversal = await engine.reverse_transaction(
        session,
        transaction_id,
        reason=reason,
        created_by=created_by,
        correlation_id=correlation_id,
    )

    # Discover the wallet(s) touched by the reversed legs for events/audit.
    result = await session.execute(select(LedgerEntry).where(LedgerEntry.transaction_id == txn.id))
    touched_wallets: set[UUID] = set()
    for leg in result.scalars().all():
        account = await session.get(_LA, leg.ledger_account_id)
        if account is not None and account.wallet_id is not None:
            touched_wallets.add(account.wallet_id)

    reversal_legs = (
        (
            await session.execute(
                select(LedgerEntry).where(LedgerEntry.transaction_id == reversal.id)
            )
        )
        .scalars()
        .all()
    )
    amount_kobo = reversal_legs[0].amount if reversal_legs else 0

    # Direction is per wallet: a reversal credits the account that was
    # originally debited and debits the account that was originally credited.
    # A single global 'credited' flag applied to every touched wallet lies
    # about the sender of a user-to-user transfer (M3).
    legs_by_wallet: dict[UUID, list[LedgerEntry]] = {}
    for leg in reversal_legs:
        account = await session.get(_LA, leg.ledger_account_id)
        if account is not None and account.wallet_id is not None:
            legs_by_wallet.setdefault(account.wallet_id, []).append(leg)

    for wallet_id, legs in legs_by_wallet.items():
        wallet = await get_wallet(session, wallet_id)
        if wallet is None:
            continue
        credited = any(leg.entry_type == "credit" for leg in legs)
        wallet_amount = sum(leg.amount for leg in legs)
        await wallet_events.publish_wallet_event(
            session,
            wallet_events.EVENT_WALLET_CREDITED if credited else wallet_events.EVENT_WALLET_DEBITED,
            user_id=wallet.user_id,
            reason=reason,
            correlation_id=correlation_id,
            payload={
                "transaction_id": str(reversal.id),
                "reverses": str(transaction_id),
                "amount_kobo": wallet_amount,
                "currency": txn.currency,
            },
        )
    await wallet_events.publish_wallet_event(
        session,
        wallet_events.EVENT_TRANSACTION_REVERSED,
        user_id=None,
        reason=reason,
        correlation_id=correlation_id,
        payload={
            "transaction_id": str(reversal.id),
            "reverses": str(transaction_id),
            "currency": txn.currency,
            "amount_kobo": amount_kobo,
        },
    )
    return reversal


# ------------------------------------------------------------------ helpers


async def require_active_wallet_for_user(
    session: AsyncSession, user_id: UUID, currency: str
) -> Wallet:
    wallet = await get_default_wallet(session, user_id, currency)
    if wallet is None:
        raise WalletNotFound()
    if wallet.status != WALLET_STATUS_ACTIVE:
        from app.wallet.exceptions import WalletNotActive

        raise WalletNotActive(detail=f"Wallet is {wallet.status}")
    return wallet


async def _user_account(session: AsyncSession, wallet_id: UUID) -> LedgerAccount:
    account = await get_user_account(session, wallet_id)
    if account is None:
        raise LedgerAccountNotFound(detail=f"No user_wallet account for wallet {wallet_id}")
    return account


async def _require_available(
    session: AsyncSession, account: LedgerAccount, amount_kobo: int, held_reduction: int = 0
) -> None:
    """Available-balance gate, called under the account row lock.

    Available = ledger balance - active holds for the wallet. Because the
    check runs while holding SELECT ... FOR UPDATE on the account row,
    concurrent commands serialize and cannot overspend. ``held_reduction``
    excludes the hold being consumed right now (capture), whose reserved
    funds legitimately cover the outgoing amount.
    """
    if account.wallet_id is None:
        return  # platform/system accounts are exempt
    if amount_kobo < 1:
        from app.wallet.exceptions import InvalidAmount

        raise InvalidAmount()
    if account.status != "active":
        from app.wallet.exceptions import WalletAccountClosed

        raise WalletAccountClosed()
    available = await _available_locked(session, account, held_reduction)
    if available < amount_kobo:
        raise InsufficientFunds(
            detail=f"Insufficient available balance (available={available}, required={amount_kobo})"
        )


async def _available_locked(
    session: AsyncSession, account: LedgerAccount, held_reduction: int = 0
) -> int:
    """Snapshots the account's funds position under its row lock.

    Requires account_balance() and the wallet's hold sum; both read
    committed data that no concurrent writer can change because the account
    row is locked (every money-moving command locks before writing).
    """
    current = await balances.account_balance(session, account.id)
    held = await balances.held_balance(session, account.wallet_id)
    return current.ledger_balance - (held - held_reduction)


async def _publish_movement_events(
    session: AsyncSession,
    *,
    wallet: Wallet,
    txn_id: UUID,
    amount_kobo: int,
    currency: str,
    correlation_id: str | None,
    credited: bool,
    reference_type: str | None = None,
    reference_id: UUID | None = None,
) -> None:
    await wallet_events.publish_wallet_event(
        session,
        wallet_events.EVENT_TRANSACTION_POSTED,
        user_id=wallet.user_id,
        correlation_id=correlation_id,
        payload={
            "transaction_id": str(txn_id),
            "currency": currency,
            "amount_kobo": amount_kobo,
        },
    )
    await wallet_events.publish_wallet_event(
        session,
        wallet_events.EVENT_WALLET_CREDITED if credited else wallet_events.EVENT_WALLET_DEBITED,
        user_id=wallet.user_id,
        correlation_id=correlation_id,
        payload={
            "transaction_id": str(txn_id),
            "amount_kobo": amount_kobo,
            "currency": currency,
            "reference_type": reference_type,
            "reference_id": str(reference_id) if reference_id else None,
        },
    )


async def _require_active_hold(session: AsyncSession, hold_id: UUID, target: str) -> Hold:
    hold = await get_hold(session, hold_id)
    if hold is None:
        raise HoldNotFound()
    if hold.status != HOLD_ACTIVE:
        raise IllegalHoldTransition(hold.status, target)
    return hold


async def _finalize_hold_event(
    session: AsyncSession,
    hold: Hold,
    event_type: str,
    correlation_id: str | None,
    user_id: UUID | None = None,
) -> None:
    await wallet_events.publish_wallet_event(
        session,
        event_type,
        user_id=user_id,
        correlation_id=correlation_id,
        payload={"hold_id": str(hold.id), "amount_kobo": hold.amount, "currency": hold.currency},
    )
