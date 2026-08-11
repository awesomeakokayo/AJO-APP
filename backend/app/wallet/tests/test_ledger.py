"""Ledger engine invariants: balancing, account validation, idempotency,
state machine, immutability, reversal mirroring."""

import uuid

import pytest
from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.wallet.balances import account_balance
from app.wallet.constants import ENTRY_CREDIT, ENTRY_DEBIT, TXN_POSTED, TXN_REVERSED
from app.wallet.exceptions import (
    AmountExceedsLimit,
    CurrencyMismatch,
    IdempotencyConflict,
    IllegalTransactionTransition,
    InvalidAmount,
    LedgerAccountNotFound,
    ReversalNotAllowed,
    TransactionAlreadyReversed,
    UnbalancedEntries,
    WalletAccountClosed,
)
from app.wallet.ledger import (
    PostingEntry,
    begin_transaction,
    post_transaction,
    reverse_transaction,
    transition_transaction,
)
from app.wallet.models import LedgerAccount, LedgerEntry, Transaction
from app.wallet.repository import get_or_create_system_account


async def _account(session: AsyncSession, account_type: str = "system_reserve") -> LedgerAccount:
    """Idempotent platform-scoped account (system singletons per type)."""
    return await get_or_create_system_account(session, account_type)


async def _pair(session: AsyncSession) -> tuple[LedgerAccount, LedgerAccount]:
    return await _account(session, "ajo_platform"), await _account(session, "system_reserve")


async def _legs(session: AsyncSession, txn_id) -> list[LedgerEntry]:
    result = await session.execute(select(LedgerEntry).where(LedgerEntry.transaction_id == txn_id))
    return list(result.scalars().all())


async def test_balanced_post_creates_posted_transaction(session: AsyncSession):
    a, b = await _pair(session)
    before_a = (await account_balance(session, a.id)).ledger_balance
    before_b = (await account_balance(session, b.id)).ledger_balance
    txn, created = await post_transaction(
        session,
        transaction_type="wallet_credit",
        currency="NGN",
        entries=[
            PostingEntry(a.id, ENTRY_DEBIT, 5000),
            PostingEntry(b.id, ENTRY_CREDIT, 5000),
        ],
    )
    assert created is True
    assert txn.status == TXN_POSTED
    assert txn.posted_at is not None
    assert (await account_balance(session, b.id)).ledger_balance == before_b + 5000
    assert (await account_balance(session, a.id)).ledger_balance == before_a - 5000


async def test_unbalanced_entries_rejected(session: AsyncSession):
    a, b = await _pair(session)
    with pytest.raises(UnbalancedEntries):
        await post_transaction(
            session,
            transaction_type="wallet_credit",
            currency="NGN",
            entries=[PostingEntry(a.id, ENTRY_DEBIT, 5000), PostingEntry(b.id, ENTRY_CREDIT, 4000)],
        )


async def test_empty_entries_rejected(session: AsyncSession):
    with pytest.raises(UnbalancedEntries):
        await post_transaction(
            session, transaction_type="wallet_credit", currency="NGN", entries=[]
        )


async def test_invalid_amounts_rejected(session: AsyncSession):
    a, b = await _pair(session)
    for bad in (0, -5, 1.5, "100"):
        with pytest.raises(InvalidAmount):
            await post_transaction(
                session,
                transaction_type="wallet_credit",
                currency="NGN",
                entries=[
                    PostingEntry(a.id, ENTRY_DEBIT, bad),
                    PostingEntry(b.id, ENTRY_CREDIT, bad),
                ],
            )
    with pytest.raises(AmountExceedsLimit):
        await post_transaction(
            session,
            transaction_type="wallet_credit",
            currency="NGN",
            entries=[
                PostingEntry(a.id, ENTRY_DEBIT, 10**21),
                PostingEntry(b.id, ENTRY_CREDIT, 10**21),
            ],
        )


async def test_unknown_account_rejected(session: AsyncSession):
    a, _ = await _pair(session)
    ghost = uuid.uuid4()
    with pytest.raises(LedgerAccountNotFound):
        await post_transaction(
            session,
            transaction_type="wallet_credit",
            currency="NGN",
            entries=[PostingEntry(a.id, ENTRY_DEBIT, 100), PostingEntry(ghost, ENTRY_CREDIT, 100)],
        )


async def test_currency_mismatch_rejected(session: AsyncSession):
    a = await _account(session)
    b = await get_or_create_system_account(session, "suspense", "USD")
    with pytest.raises(CurrencyMismatch):
        await post_transaction(
            session,
            transaction_type="wallet_credit",
            currency="NGN",
            entries=[PostingEntry(a.id, ENTRY_DEBIT, 100), PostingEntry(b.id, ENTRY_CREDIT, 100)],
        )


async def test_closed_account_rejected(session: AsyncSession):
    a = await _account(session)
    b = await get_or_create_system_account(session, "fees")
    b.status = "closed"
    session.add(b)
    await session.flush()
    with pytest.raises(WalletAccountClosed):
        await post_transaction(
            session,
            transaction_type="wallet_credit",
            currency="NGN",
            entries=[PostingEntry(a.id, ENTRY_DEBIT, 100), PostingEntry(b.id, ENTRY_CREDIT, 100)],
        )
    b.status = "active"  # restore the shared singleton for other tests
    session.add(b)
    await session.flush()


async def test_unknown_transaction_type_rejected(session: AsyncSession):
    a, b = await _pair(session)
    with pytest.raises(IllegalTransactionTransition):
        await post_transaction(
            session,
            transaction_type="bogus",
            currency="NGN",
            entries=[PostingEntry(a.id, ENTRY_DEBIT, 100), PostingEntry(b.id, ENTRY_CREDIT, 100)],
        )


async def test_idempotent_replay_returns_existing(session: AsyncSession):
    a, b = await _pair(session)
    first, created_first = await post_transaction(
        session,
        transaction_type="wallet_credit",
        currency="NGN",
        entries=[PostingEntry(a.id, ENTRY_DEBIT, 1000), PostingEntry(b.id, ENTRY_CREDIT, 1000)],
        idempotency_key="cred-1",
    )
    replay, created_again = await post_transaction(
        session,
        transaction_type="wallet_credit",
        currency="NGN",
        entries=[PostingEntry(a.id, ENTRY_DEBIT, 1000), PostingEntry(b.id, ENTRY_CREDIT, 1000)],
        idempotency_key="cred-1",
    )
    assert created_first is True
    assert created_again is False
    assert replay.id == first.id
    assert len(await _legs(session, first.id)) == 2
    assert len(await _legs(session, replay.id)) == 2  # same transaction, no re-posting


async def test_idempotency_key_with_different_payload_conflicts(session: AsyncSession):
    a, b = await _pair(session)
    await post_transaction(
        session,
        transaction_type="wallet_credit",
        currency="NGN",
        entries=[PostingEntry(a.id, ENTRY_DEBIT, 1000), PostingEntry(b.id, ENTRY_CREDIT, 1000)],
        idempotency_key="cred-2",
    )
    with pytest.raises(IdempotencyConflict):
        await post_transaction(
            session,
            transaction_type="wallet_credit",
            currency="NGN",
            entries=[PostingEntry(a.id, ENTRY_DEBIT, 2000), PostingEntry(b.id, ENTRY_CREDIT, 2000)],
            idempotency_key="cred-2",
        )


async def test_illegal_status_transition_rejected(session: AsyncSession):
    a, b = await _pair(session)
    txn, _ = await post_transaction(
        session,
        transaction_type="wallet_credit",
        currency="NGN",
        entries=[PostingEntry(a.id, ENTRY_DEBIT, 100), PostingEntry(b.id, ENTRY_CREDIT, 100)],
    )
    with pytest.raises(IllegalTransactionTransition):
        await transition_transaction(session, txn, TXN_POSTED)
    with pytest.raises(IllegalTransactionTransition):
        await transition_transaction(session, txn, "cancelled")

    await reverse_transaction(session, txn.id, reason="cleanup")
    with pytest.raises(IllegalTransactionTransition):
        await transition_transaction(session, txn, TXN_POSTED)
    with pytest.raises(IllegalTransactionTransition):
        await transition_transaction(session, txn, "cancelled")


async def test_cancel_pending_transaction(session: AsyncSession):
    a, b = await _pair(session)
    from app.wallet.constants import TXN_CANCELLED

    txn, _ = await begin_transaction(
        session,
        transaction_type="wallet_credit",
        currency="NGN",
        entries=[PostingEntry(a.id, ENTRY_DEBIT, 100), PostingEntry(b.id, ENTRY_CREDIT, 100)],
    )
    await transition_transaction(session, txn, TXN_CANCELLED)
    assert txn.status == TXN_CANCELLED
    with pytest.raises(IllegalTransactionTransition):
        await transition_transaction(session, txn, TXN_POSTED)


async def test_reversal_mirrors_legs_and_restores_balance(session: AsyncSession):
    a, b = await _pair(session)
    before_a = (await account_balance(session, a.id)).ledger_balance
    before_b = (await account_balance(session, b.id)).ledger_balance
    txn, _ = await post_transaction(
        session,
        transaction_type="wallet_credit",
        currency="NGN",
        entries=[PostingEntry(a.id, ENTRY_DEBIT, 2500), PostingEntry(b.id, ENTRY_CREDIT, 2500)],
        description="funding",
    )
    reversal = await reverse_transaction(session, txn.id, reason="test reversal")
    assert reversal.status == TXN_POSTED
    assert reversal.transaction_type == "reversal"

    original = await session.get(Transaction, txn.id)
    assert original.status == TXN_REVERSED
    assert original.reversed_at is not None
    assert original.description == "funding"  # preserved, not mutated

    rev_legs = await _legs(session, reversal.id)
    assert {leg.entry_type for leg in rev_legs} == {ENTRY_DEBIT, ENTRY_CREDIT}
    assert sum(leg.amount for leg in rev_legs) == 5000
    assert (await account_balance(session, b.id)).ledger_balance == before_b
    assert (await account_balance(session, a.id)).ledger_balance == before_a


async def test_double_reversal_rejected(session: AsyncSession):
    a, b = await _pair(session)
    txn, _ = await post_transaction(
        session,
        transaction_type="wallet_credit",
        currency="NGN",
        entries=[PostingEntry(a.id, ENTRY_DEBIT, 100), PostingEntry(b.id, ENTRY_CREDIT, 100)],
    )
    await reverse_transaction(session, txn.id, reason="first")
    with pytest.raises(TransactionAlreadyReversed):
        await reverse_transaction(session, txn.id, reason="second")


async def test_reversal_of_non_posted_rejected(session: AsyncSession):
    from app.wallet.constants import TXN_FAILED

    a, b = await _pair(session)
    txn, _ = await begin_transaction(
        session,
        transaction_type="wallet_credit",
        currency="NGN",
        entries=[PostingEntry(a.id, ENTRY_DEBIT, 100), PostingEntry(b.id, ENTRY_CREDIT, 100)],
    )
    await transition_transaction(session, txn, TXN_FAILED)
    with pytest.raises(ReversalNotAllowed):
        await reverse_transaction(session, txn.id, reason="nope")


async def test_missing_transaction_reversal(session: AsyncSession):
    with pytest.raises(Exception):
        await reverse_transaction(session, uuid.uuid4(), reason="ghost")


async def test_posted_transaction_cannot_be_deleted(session: AsyncSession):
    """Immutability backstop: DB RESTRICT FK blocks deleting a transaction."""
    a, b = await _pair(session)
    txn, _ = await post_transaction(
        session,
        transaction_type="wallet_credit",
        currency="NGN",
        entries=[PostingEntry(a.id, ENTRY_DEBIT, 100), PostingEntry(b.id, ENTRY_CREDIT, 100)],
    )
    with pytest.raises(IntegrityError):
        await session.execute(delete(Transaction).where(Transaction.id == txn.id))
        await session.flush()
    await session.rollback()


async def test_global_ledger_always_nets_zero(session: AsyncSession):
    a = await _account(session, "ajo_platform")
    b = await _account(session, "system_reserve")
    c = await _account(session, "suspense")
    await post_transaction(
        session,
        transaction_type="wallet_credit",
        currency="NGN",
        entries=[PostingEntry(a.id, ENTRY_DEBIT, 700), PostingEntry(b.id, ENTRY_CREDIT, 700)],
    )
    await post_transaction(
        session,
        transaction_type="internal_transfer",
        currency="NGN",
        entries=[PostingEntry(b.id, ENTRY_DEBIT, 300), PostingEntry(c.id, ENTRY_CREDIT, 300)],
    )
    total = await session.execute(
        select(
            func.sum(LedgerEntry.amount).filter(LedgerEntry.entry_type == ENTRY_DEBIT)
            - func.sum(LedgerEntry.amount).filter(LedgerEntry.entry_type == ENTRY_CREDIT)
        )
    )
    assert (total.scalar() or 0) == 0
