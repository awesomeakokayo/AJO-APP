"""Double-entry ledger engine: balanced posting, state machine, reversal.

The engine is the only place where `transactions` and `ledger_entries` rows
are created. Invariants enforced here hold for every code path:

    * every transaction posts an equal sum of debits and credits
    * entries mount on active, same-currency ledger accounts
    * amounts are positive integral minor units
    * status changes follow the legal transition map (constants.TXN_TRANSITIONS)
    * entries are never updated or deleted; reversal creates a compensating
      transaction with mirrored legs and marks the original REVERSED

Money movement commands in the service layer run their funds checks under
per-account row locks (SELECT ... FOR UPDATE on ledger_accounts); the engine
itself does not know about funds — it only guarantees balance.
"""

from dataclasses import dataclass
from datetime import datetime, timezone
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.wallet.constants import (
    ENTRY_CREDIT,
    ENTRY_DEBIT,
    ENTRY_TYPES,
    MAX_TRANSACTION_AMOUNT,
    TXN_POSTED,
    TXN_REVERSAL,
    TXN_REVERSED,
    TXN_TRANSITIONS,
    TXN_TYPES,
)
from app.wallet.exceptions import (
    AmountExceedsLimit,
    CurrencyMismatch,
    IdempotencyConflict,
    IllegalTransactionTransition,
    InvalidAmount,
    LedgerAccountNotFound,
    ReversalNotAllowed,
    TransactionAlreadyReversed,
    TransactionNotFound,
    UnbalancedEntries,
    WalletAccountClosed,
)
from app.wallet.models import LedgerAccount, LedgerEntry, Transaction


def _now() -> datetime:
    return datetime.now(timezone.utc)


@dataclass(frozen=True)
class PostingEntry:
    """One leg of a double-entry posting (never mutated after creation)."""

    ledger_account_id: UUID
    entry_type: str
    amount: int
    description: str | None = None
    reference_type: str | None = None
    reference_id: UUID | None = None


async def transition_transaction(session: AsyncSession, txn: Transaction, target: str) -> None:
    """Move a transaction to `target` if the transition map allows it."""
    allowed = TXN_TRANSITIONS.get(txn.status, set())
    if target not in allowed:
        raise IllegalTransactionTransition(txn.status, target)
    txn.status = target
    if target == TXN_POSTED:
        txn.posted_at = _now()
    if target == TXN_REVERSED:
        txn.reversed_at = _now()
    session.add(txn)


async def begin_transaction(
    session: AsyncSession,
    *,
    transaction_type: str,
    currency: str,
    entries: list[PostingEntry],
    idempotency_key: str | None = None,
    reference_type: str | None = None,
    reference_id: UUID | None = None,
    description: str | None = None,
    created_by: UUID | None = None,
    correlation_id: str | None = None,
    metadata: dict | None = None,
) -> tuple[Transaction, bool]:
    """Create a PENDING transaction with its entries (staged, not committed).

    Returns (transaction, created). Idempotency: when `idempotency_key` is
    given and a transaction already exists with that key, the existing
    transaction is returned with created=False *if* the incoming request
    matches it exactly (type, currency, legs); a different request with the
    same key raises IdempotencyConflict.
    """
    if transaction_type not in TXN_TYPES:
        raise IllegalTransactionTransition(transaction_type, "post")
    if currency.upper() != currency:
        raise CurrencyMismatch()
    if not entries:
        raise UnbalancedEntries()
    if idempotency_key is not None:
        existing = await _find_by_idempotency_key(session, idempotency_key)
        if existing is not None:
            if await _matches(session, existing, transaction_type, currency, entries):
                return existing, False
            raise IdempotencyConflict()

    _validate_entries(entries, currency)
    await validate_accounts(session, {e.ledger_account_id for e in entries}, currency)

    txn = Transaction(
        transaction_type=transaction_type,
        status="pending",
        currency=currency,
        idempotency_key=idempotency_key,
        reference_type=reference_type,
        reference_id=reference_id,
        description=description,
        created_by=created_by,
        correlation_id=correlation_id,
        metadata_=metadata or {},
    )
    session.add(txn)
    try:
        await session.flush()
    except IntegrityError:
        # Concurrent duplicate with the same idempotency key: the unique
        # partial index rejected our insert. Roll back this transaction's
        # staged work, re-resolve the winner and replay-check it.
        await session.rollback()
        if idempotency_key is None:
            raise
        winner = await _find_by_idempotency_key(session, idempotency_key)
        if winner is not None and await _matches(
            session, winner, transaction_type, currency, entries
        ):
            return winner, False
        raise IdempotencyConflict()

    for entry in entries:
        session.add(
            LedgerEntry(
                transaction_id=txn.id,
                ledger_account_id=entry.ledger_account_id,
                entry_type=entry.entry_type,
                amount=entry.amount,
                currency=currency,
                reference_type=entry.reference_type,
                reference_id=entry.reference_id,
                description=entry.description,
                metadata_={},
            )
        )
    await session.flush()
    return txn, True


async def post_transaction(
    session: AsyncSession,
    *,
    transaction_type: str,
    currency: str,
    entries: list[PostingEntry],
    idempotency_key: str | None = None,
    reference_type: str | None = None,
    reference_id: UUID | None = None,
    description: str | None = None,
    created_by: UUID | None = None,
    correlation_id: str | None = None,
    metadata: dict | None = None,
) -> tuple[Transaction, bool]:
    """Create and POST a balanced transaction atomically (commit by caller).

    Returns (transaction, created) where created=False signals an idempotent
    replay of an existing transaction (no duplicate side effects allowed).
    """
    txn, created = await begin_transaction(
        session,
        transaction_type=transaction_type,
        currency=currency,
        entries=entries,
        idempotency_key=idempotency_key,
        reference_type=reference_type,
        reference_id=reference_id,
        description=description,
        created_by=created_by,
        correlation_id=correlation_id,
        metadata=metadata,
    )
    if created:
        await transition_transaction(session, txn, TXN_POSTED)
        await session.flush()
    return txn, created


async def reverse_transaction(
    session: AsyncSession,
    transaction_id: UUID,
    *,
    reason: str,
    actor: str = "system",
    created_by: UUID | None = None,
    correlation_id: str | None = None,
    metadata: dict | None = None,
) -> Transaction:
    """Compensate a POSTED transaction with a mirrored REVERSAL transaction.

    The original transaction is preserved (immutability requirement) and
    marked REVERSED; reversal legs are the exact mirror (debit<->credit) so
    the ledger stays balanced and every monetary claim remains traceable.
    """
    txn = await session.get(Transaction, transaction_id)
    if txn is None:
        raise TransactionNotFound()
    if txn.status == TXN_REVERSED:
        raise TransactionAlreadyReversed()
    if txn.status != TXN_POSTED:
        raise ReversalNotAllowed(
            detail=f"Only posted transactions can be reversed (status={txn.status})"
        )

    result = await session.execute(select(LedgerEntry).where(LedgerEntry.transaction_id == txn.id))
    legs = result.scalars().all()
    mirrored = [
        PostingEntry(
            ledger_account_id=leg.ledger_account_id,
            entry_type=ENTRY_CREDIT if leg.entry_type == ENTRY_DEBIT else ENTRY_DEBIT,
            amount=leg.amount,
            description=leg.description,
            reference_type=leg.reference_type,
            reference_id=leg.reference_id,
        )
        for leg in legs
    ]

    reversal, _ = await begin_transaction(
        session,
        transaction_type=TXN_REVERSAL,
        currency=txn.currency,
        entries=mirrored,
        reference_type=txn.reference_type,
        reference_id=txn.reference_id,
        description=f"Reversal: {txn.description or txn.transaction_type}",
        created_by=created_by,
        correlation_id=correlation_id,
        metadata={**(metadata or {}), "reverses_transaction": str(txn.id), "reason": reason},
    )
    await transition_transaction(session, reversal, TXN_POSTED)
    await transition_transaction(session, txn, TXN_REVERSED)
    await session.flush()
    return reversal


async def _find_by_idempotency_key(
    session: AsyncSession, idempotency_key: str
) -> Transaction | None:
    result = await session.execute(
        select(Transaction).where(Transaction.idempotency_key == idempotency_key)
    )
    return result.scalar_one_or_none()


async def _matches(
    session: AsyncSession,
    existing: Transaction,
    transaction_type: str,
    currency: str,
    entries: list[PostingEntry],
) -> bool:
    """True if the existing idempotency-keyed transaction matches this replay."""
    if existing.transaction_type != transaction_type or existing.currency != currency:
        return False
    result = await session.execute(
        select(LedgerEntry).where(LedgerEntry.transaction_id == existing.id)
    )
    stored = {(e.ledger_account_id, e.entry_type, e.amount) for e in result.scalars().all()}
    incoming = {(e.ledger_account_id, e.entry_type, e.amount) for e in entries}
    return stored == incoming


def _validate_entries(entries: list[PostingEntry], currency: str) -> None:
    if any(entry.entry_type not in ENTRY_TYPES for entry in entries):
        raise InvalidAmount(detail="Invalid entry type")
    if any(
        not isinstance(entry.amount, int) or isinstance(entry.amount, bool) or entry.amount < 1
        for entry in entries
    ):
        raise InvalidAmount(detail="Each entry amount must be a positive integer of minor units")
    if any(entry.amount > MAX_TRANSACTION_AMOUNT for entry in entries):
        raise AmountExceedsLimit(detail="Entry amount exceeds the per-transaction ceiling")
    debits = sum(entry.amount for entry in entries if entry.entry_type == ENTRY_DEBIT)
    credits = sum(entry.amount for entry in entries if entry.entry_type == ENTRY_CREDIT)
    if debits != credits:
        raise UnbalancedEntries()


async def validate_accounts(
    session: AsyncSession, account_ids: set[UUID], currency: str
) -> dict[UUID, LedgerAccount]:
    """Load and validate the accounts a posting touches (active, same currency)."""
    if not account_ids:
        raise UnbalancedEntries()
    result = await session.execute(select(LedgerAccount).where(LedgerAccount.id.in_(account_ids)))
    accounts = {acc.id: acc for acc in result.scalars().all()}
    missing = account_ids - set(accounts)
    if missing:
        raise LedgerAccountNotFound(detail=f"Ledger account not found: {missing.pop()}")
    for acc in accounts.values():
        if acc.currency != currency:
            raise CurrencyMismatch(
                detail=f"Ledger account {acc.id} is {acc.currency}, not {currency}"
            )
        if acc.status != "active":
            raise WalletAccountClosed(detail=f"Ledger account {acc.id} is {acc.status}")
    return accounts
