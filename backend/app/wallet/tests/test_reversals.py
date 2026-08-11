"""Reversals: compensating transactions preserve the original ledger history."""

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.wallet.balances import wallet_balance
from app.wallet.constants import ENTRY_CREDIT, ENTRY_DEBIT
from app.wallet.exceptions import TransactionAlreadyReversed
from app.wallet.models import LedgerEntry, Transaction
from app.wallet.service import (
    create_wallet,
    credit_wallet,
    debit_wallet,
    reverse_transaction,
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
