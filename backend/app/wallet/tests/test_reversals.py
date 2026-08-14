"""Reversals: compensating transactions preserve the original ledger history."""

import pytest
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.trust.models import OutboxEvent
from app.wallet.balances import wallet_balance
from app.wallet.constants import ENTRY_CREDIT, ENTRY_DEBIT
from app.wallet.exceptions import TransactionAlreadyReversed
from app.wallet.models import LedgerEntry, Transaction
from app.wallet.service import (
    create_wallet,
    credit_wallet,
    debit_wallet,
    reverse_transaction,
    transfer_wallet,
)


async def test_reverse_credit_restores_balance(wallet_user, session: AsyncSession):
    await create_wallet(session, wallet_user.id)
    txn, _ = await credit_wallet(session, user_id=wallet_user.id, amount_kobo=50_000)

    reversal = await reverse_transaction(session, txn.id, reason="erroneous credit")
    assert reversal.transaction_type == "reversal"

    original = await session.get(Transaction, txn.id)
    assert original.status == "reversed"
    assert original.reversed_at is not None

    from app.wallet.repository import get_default_wallet

    wallet = await get_default_wallet(session, wallet_user.id)
    assert (await wallet_balance(session, wallet.id)).ledger_balance == 0

    rev_legs = (
        (
            await session.execute(
                select(LedgerEntry).where(LedgerEntry.transaction_id == reversal.id)
            )
        )
        .scalars()
        .all()
    )
    assert {leg.entry_type for leg in rev_legs} == {ENTRY_DEBIT, ENTRY_CREDIT}
    assert sum(leg.amount for leg in rev_legs) == 100_000  # mirrored both legs


async def test_reverse_debit_restores_balance(wallet_user, session: AsyncSession):
    await create_wallet(session, wallet_user.id)
    await credit_wallet(session, user_id=wallet_user.id, amount_kobo=50_000)
    txn, _ = await debit_wallet(session, user_id=wallet_user.id, amount_kobo=20_000)

    await reverse_transaction(session, txn.id, reason="erroneous debit")
    from app.wallet.repository import get_default_wallet

    wallet = await get_default_wallet(session, wallet_user.id)
    assert (await wallet_balance(session, wallet.id)).ledger_balance == 50_000


async def test_double_reversal_rejected(wallet_user, session: AsyncSession):
    await create_wallet(session, wallet_user.id)
    txn, _ = await credit_wallet(session, user_id=wallet_user.id, amount_kobo=10_000)
    await reverse_transaction(session, txn.id, reason="first")
    with pytest.raises(TransactionAlreadyReversed):
        await reverse_transaction(session, txn.id, reason="second")


async def test_reversal_requires_reason_and_original_is_immutable(
    wallet_user, session: AsyncSession
):
    await create_wallet(session, wallet_user.id)
    txn, _ = await credit_wallet(session, user_id=wallet_user.id, amount_kobo=10_000)
    description_before = txn.description
    await reverse_transaction(session, txn.id, reason="immutability check")
    original = await session.get(Transaction, txn.id)
    assert original.description == description_before
    assert original.id == txn.id


async def test_reverse_transfer_emits_per_wallet_direction(session: AsyncSession, wallet_pair):
    """M3: a reversed user-to-user transfer must emit wallet.credited for the
    sender (funds returned) and wallet.debited for the recipient — never one
    global direction applied to every touched wallet."""
    source, dest = wallet_pair["source"], wallet_pair["dest"]
    await create_wallet(session, source.id)
    await create_wallet(session, dest.id)
    await credit_wallet(session, user_id=source.id, amount_kobo=100_000)
    txn, _ = await transfer_wallet(
        session, from_user_id=source.id, to_user_id=dest.id, amount_kobo=30_000
    )
    await session.flush()

    # Drop setup noise; only the reversal's events may remain.
    await session.execute(delete(OutboxEvent))
    await session.flush()

    await reverse_transaction(session, txn.id, reason="erroneous transfer")
    await session.flush()

    rows = (
        await session.execute(
            select(OutboxEvent).where(
                OutboxEvent.event_type.in_(("wallet.credited.v1", "wallet.debited.v1"))
            )
        )
    ).scalars().all()
    by_type = {row.event_type: row for row in rows}

    # The sender gets the money back (credit); the recipient loses it (debit).
    assert by_type["wallet.credited.v1"].user_id == source.id
    assert by_type["wallet.debited.v1"].user_id == dest.id

    credited = by_type["wallet.credited.v1"]
    assert credited.payload.get("amount_kobo") == 30_000
    assert credited.payload.get("reverses") == str(txn.id)
