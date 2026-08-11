"""Edge-case coverage: service guards, repository filters, reconciliation
detectors, exception surfaces and the ledger's concurrent-collision absorb
path. These tests exist to keep wallet coverage at or above the 95% gate."""

import asyncio
import uuid

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.base import async_session_factory
from app.shared.events import DomainEvent
from app.wallet.exceptions import (
    CurrencyMismatch,
    HoldNotFound,
    IllegalSettlementTransition,
    InvalidAmount,
    LedgerAccountNotFound,
    SettlementNotFound,
    TransactionNotFound,
    UnbalancedEntries,
    WalletAccountClosed,
    WalletAlreadyExists,
    WalletNotActive,
    WalletNotFound,
)
from app.wallet.ledger import ENTRY_CREDIT, ENTRY_DEBIT, PostingEntry, post_transaction
from app.wallet.models import LedgerAccount, Transaction
from app.wallet.reconciliation import (
    reconcile_account,
    reconcile_transaction,
    reconcile_wallet,
)
from app.wallet.repository import (
    get_account,
    get_or_create_system_account,
    get_wallets_for_user,
    list_wallet_holds,
    list_wallet_settlements,
    list_wallet_transactions,
)
from app.wallet.service import (
    _require_available,
    capture_hold,
    create_hold,
    create_settlement,
    create_wallet,
    credit_wallet,
    fail_settlement,
    release_hold,
    reverse_settlement,
    reverse_transaction,
    settle_settlement,
)
from app.wallet.subscriber import _log_only


async def _user_account_row(session: AsyncSession, wallet_id) -> LedgerAccount:
    return (
        (
            await session.execute(
                select(LedgerAccount).where(
                    LedgerAccount.wallet_id == wallet_id,
                    LedgerAccount.account_type == "user_wallet",
                )
            )
        )
        .scalars()
        .first()
    )


# ------------------------------------------------------------------ services


async def test_capture_missing_hold_rejected(wallet_user, session: AsyncSession):
    with pytest.raises(HoldNotFound):
        await capture_hold(session, hold_id=uuid.uuid4(), destination_account_id=uuid.uuid4())


async def test_capture_missing_destination_rejected(wallet_user, session: AsyncSession):
    wallet, _ = await create_wallet(session, wallet_user.id)
    await credit_wallet(session, user_id=wallet_user.id, amount_kobo=10_000)
    hold = await create_hold(session, wallet_id=wallet.id, amount_kobo=1_000)
    with pytest.raises(LedgerAccountNotFound):
        await capture_hold(session, hold_id=hold.id, destination_account_id=uuid.uuid4())


async def test_capture_currency_mismatch_rejected(wallet_user, session: AsyncSession):
    from app.wallet.repository import get_or_create_system_account

    wallet, _ = await create_wallet(session, wallet_user.id)
    await credit_wallet(session, user_id=wallet_user.id, amount_kobo=10_000)
    hold = await create_hold(session, wallet_id=wallet.id, amount_kobo=1_000)
    usd = await get_or_create_system_account(session, "system_reserve", "USD")
    with pytest.raises(CurrencyMismatch):
        await capture_hold(session, hold_id=hold.id, destination_account_id=usd.id)


async def test_fail_settled_settlement_rejected(wallet_user, session: AsyncSession):
    wallet, _ = await create_wallet(session, wallet_user.id)
    await credit_wallet(session, user_id=wallet_user.id, amount_kobo=10_000)
    settlement = await create_settlement(session, wallet_id=wallet.id, amount_kobo=2_000)
    await settle_settlement(session, settlement.id)
    with pytest.raises(IllegalSettlementTransition):
        await fail_settlement(session, settlement.id, reason="too late")


async def test_reverse_missing_settlement_rejected(session: AsyncSession):
    with pytest.raises(SettlementNotFound):
        await reverse_settlement(session, uuid.uuid4(), reason="ghost")


async def test_reverse_missing_transaction_rejected(session: AsyncSession):
    with pytest.raises(TransactionNotFound):
        await reverse_transaction(session, uuid.uuid4(), reason="ghost")


async def test_require_available_exempts_system_accounts(session: AsyncSession):
    from app.wallet.repository import get_or_create_system_account

    system = await get_or_create_system_account(session, "fees")
    await _require_available(session, system, 1)  # no raise


async def test_require_available_rejects_zero_and_closed(wallet_user, session: AsyncSession):
    wallet, _ = await create_wallet(session, wallet_user.id)
    account = await _user_account_row(session, wallet.id)
    with pytest.raises(InvalidAmount):
        await _require_available(session, account, 0)
    account.status = "closed"
    session.add(account)
    await session.flush()
    with pytest.raises(WalletAccountClosed):
        await _require_available(session, account, 5)


async def test_credit_without_user_account_raises(wallet_user, session: AsyncSession):
    wallet, _ = await create_wallet(session, wallet_user.id)
    account = await _user_account_row(session, wallet.id)
    await session.delete(account)
    await session.flush()
    with pytest.raises(LedgerAccountNotFound):
        await credit_wallet(session, user_id=wallet_user.id, amount_kobo=100)


# ---------------------------------------------------------------- repository


async def test_repository_account_and_wallet_edges(wallet_user, session: AsyncSession):
    wallet, _ = await create_wallet(session, wallet_user.id)
    prov = await _user_account_row(session, wallet.id)
    assert (await get_account(session, prov.id)) is not None
    assert await get_account(session, uuid.uuid4()) is None

    usd_wallet, _ = await create_wallet(session, wallet_user.id, currency="USD")
    both = await get_wallets_for_user(session, wallet_user.id)
    assert len(both) == 2
    only = await get_wallets_for_user(session, wallet_user.id, currency="USD")
    assert [w.id for w in only] == [usd_wallet.id]


async def test_list_transactions_filters_offset_and_empty(wallet_user, session: AsyncSession):
    wallet, _ = await create_wallet(session, wallet_user.id)
    await credit_wallet(session, user_id=wallet_user.id, amount_kobo=10_000)

    empty_wallet, _ = await create_wallet(session, wallet_user.id, currency="USD")
    for acc in (
        (
            await session.execute(
                select(LedgerAccount).where(LedgerAccount.wallet_id == empty_wallet.id)
            )
        )
        .scalars()
        .all()
    ):
        await session.delete(acc)
    await session.flush()
    assert await list_wallet_transactions(session, empty_wallet.id) == []

    posted = await list_wallet_transactions(session, wallet.id, status="posted")
    assert len(posted) == 1
    assert await list_wallet_transactions(session, wallet.id, status="cancelled") == []
    assert (
        await list_wallet_transactions(session, wallet.id, transaction_type="wallet_credit")
        == posted
    )
    assert await list_wallet_transactions(session, wallet.id, offset=1) == []


async def test_list_holds_and_settlements_status_filters(wallet_user, session: AsyncSession):
    wallet, _ = await create_wallet(session, wallet_user.id)
    await credit_wallet(session, user_id=wallet_user.id, amount_kobo=10_000)
    hold = await create_hold(session, wallet_id=wallet.id, amount_kobo=1_000)
    assert len(await list_wallet_holds(session, wallet.id, status="active")) == 1
    await release_hold(session, hold.id)
    assert await list_wallet_holds(session, wallet.id, status="active") == []
    assert len(await list_wallet_holds(session, wallet.id, status="released")) == 1

    settlement = await create_settlement(
        session,
        wallet_id=wallet.id,
        amount_kobo=500,
        reference_type="ref",
        reference_id=uuid.uuid4(),
    )
    assert len(await list_wallet_settlements(session, wallet.id, status="pending")) == 1
    await settle_settlement(session, settlement.id)
    assert await list_wallet_settlements(session, wallet.id, status="pending") == []
    assert len(await list_wallet_settlements(session, wallet.id, status="settled")) == 1


# ----------------------------------------------------------- reconciliation


async def test_posted_transaction_without_legs_finding(wallet_user, session: AsyncSession):
    txn = Transaction(transaction_type="wallet_credit", status="posted", currency="NGN")
    session.add(txn)
    await session.flush()
    findings = await reconcile_transaction(session, txn.id)
    assert any("no ledger entries" in f.message for f in findings)


async def test_missing_account_finding(session: AsyncSession):
    findings = await reconcile_account(session, uuid.uuid4())
    assert any("missing" in f.message for f in findings)


async def test_negative_wallet_balance_finding(wallet_user, session: AsyncSession):
    wallet, _ = await create_wallet(session, wallet_user.id)
    account = await _user_account_row(session, wallet.id)
    reserve = await get_or_create_system_account(session, "system_reserve")
    await post_transaction(
        session,
        transaction_type="internal_transfer",
        currency="NGN",
        entries=[
            PostingEntry(account.id, ENTRY_DEBIT, 5_000),
            PostingEntry(reserve.id, ENTRY_CREDIT, 5_000),
        ],
    )
    findings = await reconcile_wallet(session, wallet.id)
    assert any("negative" in f.message.lower() for f in findings)


# ------------------------------------------------------------------- ledger


async def test_orchestrated_idempotency_collision_absorbed():
    """A concurrent post with the same key whose insert loses the unique-index
    race is rolled back and re-resolved to the winner (created=False)."""
    from app.wallet.ledger import begin_transaction, post_transaction

    async with async_session_factory() as session:
        a = await get_or_create_system_account(session, "ajo_platform")
        b = await get_or_create_system_account(session, "system_reserve")
        await session.commit()
        a_id, b_id = a.id, b.id

    key = f"orchestrated-{uuid.uuid4()}"
    entries = [PostingEntry(a_id, ENTRY_DEBIT, 10_000), PostingEntry(b_id, ENTRY_CREDIT, 10_000)]

    async def _post_same():
        async with async_session_factory() as session:
            txn, created = await post_transaction(
                session,
                transaction_type="wallet_credit",
                currency="NGN",
                entries=entries,
                idempotency_key=key,
            )
            await session.commit()
            return txn.id, created

    async with async_session_factory() as first:
        txn_a, created_a = await begin_transaction(
            first,
            transaction_type="wallet_credit",
            currency="NGN",
            entries=entries,
            idempotency_key=key,
        )
        second_task = asyncio.create_task(_post_same())
        done, _ = await asyncio.wait({second_task}, timeout=1.0)
        assert not done, "second post did not block on the pending unique row"
        await first.commit()
        txn_b_id, created_b = await second_task

    assert created_a is True
    assert created_b is False
    assert str(txn_b_id) == str(txn_a.id)


async def test_idempotency_conflict_on_type_mismatch(session: AsyncSession):
    """Same key but a different transaction type is a conflict, not a replay."""
    from app.wallet.exceptions import IdempotencyConflict

    a = await get_or_create_system_account(session, "ajo_platform")
    b = await get_or_create_system_account(session, "system_reserve")
    await session.commit()
    entries = [PostingEntry(a.id, ENTRY_DEBIT, 10_000), PostingEntry(b.id, ENTRY_CREDIT, 10_000)]
    key = f"type-mismatch-{uuid.uuid4()}"

    await post_transaction(
        session,
        transaction_type="wallet_credit",
        currency="NGN",
        entries=entries,
        idempotency_key=key,
    )
    with pytest.raises(IdempotencyConflict):
        await post_transaction(
            session,
            transaction_type="wallet_debit",
            currency="NGN",
            entries=entries,
            idempotency_key=key,
        )


async def test_ledger_validation_edges(session: AsyncSession):
    """Lowercase currency, bogus entry type and an empty account set."""
    from app.wallet.ledger import validate_accounts

    with pytest.raises(CurrencyMismatch):
        await post_transaction(
            session,
            transaction_type="wallet_credit",
            currency="ngn",
            entries=[
                PostingEntry(uuid.uuid4(), ENTRY_DEBIT, 5),
                PostingEntry(uuid.uuid4(), ENTRY_CREDIT, 5),
            ],
        )
    with pytest.raises(InvalidAmount):
        await post_transaction(
            session,
            transaction_type="wallet_credit",
            currency="NGN",
            entries=[
                PostingEntry(uuid.uuid4(), "bogus", 5),
                PostingEntry(uuid.uuid4(), "bogus", 5),
            ],
        )
    with pytest.raises(UnbalancedEntries):
        await validate_accounts(session, set(), "NGN")


async def test_reconcile_missing_wallet_reported(session: AsyncSession):
    findings = await reconcile_wallet(session, uuid.uuid4())
    assert any(f.scope == "wallet" for f in findings)


async def test_admin_lifecycle_missing_wallet_rejected(session: AsyncSession):
    from app.wallet.service import close_wallet, freeze_wallet, restore_wallet, suspend_wallet

    missing = uuid.uuid4()
    for fn in (freeze_wallet, suspend_wallet, restore_wallet, close_wallet):
        with pytest.raises(WalletNotFound):
            await fn(session, missing, actor_user_id=uuid.uuid4(), reason="test")


async def test_settlement_edges(session: AsyncSession):
    """Missing settlement and double-settle transitions."""
    with pytest.raises(SettlementNotFound):
        await settle_settlement(session, uuid.uuid4())
    with pytest.raises(SettlementNotFound):
        await fail_settlement(session, uuid.uuid4(), reason="test")


async def test_settle_non_pending_settlement_rejected(wallet_user, session: AsyncSession):
    wallet, _ = await create_wallet(session, wallet_user.id)
    await credit_wallet(session, user_id=wallet_user.id, amount_kobo=100_000)
    settlement = await create_settlement(session, wallet_id=wallet.id, amount_kobo=10_000)
    await settle_settlement(session, settlement.id)
    with pytest.raises(IllegalSettlementTransition):
        await settle_settlement(session, settlement.id)


async def test_release_and_cancel_missing_hold_rejected(session: AsyncSession):
    from app.wallet.service import cancel_hold

    with pytest.raises(HoldNotFound):
        await release_hold(session, uuid.uuid4())
    with pytest.raises(HoldNotFound):
        await cancel_hold(session, uuid.uuid4())


async def test_suspend_happy_and_restore_blank_reason(wallet_user, session: AsyncSession):
    from app.wallet.exceptions import AdministrativeReasonRequired
    from app.wallet.service import restore_wallet, suspend_wallet
    from app.wallet.service import close_wallet

    wallet, _ = await create_wallet(session, wallet_user.id)
    suspended = await suspend_wallet(
        session, wallet.id, actor_user_id=wallet_user.id, reason="risk review"
    )
    assert suspended.status == "suspended"
    with pytest.raises(AdministrativeReasonRequired):
        await restore_wallet(session, wallet.id, actor_user_id=wallet_user.id, reason="  ")
    await restore_wallet(session, wallet.id, actor_user_id=wallet_user.id, reason="cleared")
    await close_wallet(session, wallet.id, actor_user_id=wallet_user.id, reason="done")


async def test_require_active_wallet_missing(session: AsyncSession):
    from app.wallet.repository import require_active_wallet

    with pytest.raises(WalletNotFound):
        await require_active_wallet(session, uuid.uuid4())


async def test_wallet_balance_missing_wallet(session: AsyncSession):
    from app.wallet.balances import wallet_balance

    with pytest.raises(WalletNotFound):
        await wallet_balance(session, uuid.uuid4())


# -------------------------------------------------------------- exception txt


async def test_exception_strings_and_codes():
    from app.wallet.exceptions import SettlementInProgress

    for exc in (
        HoldNotFound(),
        SettlementNotFound(),
        WalletAlreadyExists(),
        WalletNotActive(detail="Wallet is frozen"),
        SettlementInProgress(),
    ):
        assert str(exc)
        assert exc.code


# ---------------------------------------------------------------- subscriber


async def test_subscriber_log_hook_runs():
    from app.wallet.events import EVENT_FUNDS_HELD, event_type_with_version

    event = DomainEvent.build(
        type=f"{EVENT_FUNDS_HELD}",
        actor="test",
        source="wallet",
        user_id="u1",
        correlation_id="c1",
    )
    _log_only(event)  # observability hook must tolerate any envelope shape
    assert event_type_with_version(EVENT_FUNDS_HELD)  # versioning contract intact
