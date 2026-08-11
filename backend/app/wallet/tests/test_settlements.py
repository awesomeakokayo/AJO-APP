"""Settlement lifecycle: intent -> settle -> fail/reverse, funds routing."""

import uuid

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.wallet.balances import account_balance, wallet_balance
from app.wallet.exceptions import (
    DuplicateSettlementReference,
    IllegalSettlementTransition,
    InsufficientFunds,
)
from app.wallet.repository import get_or_create_system_account
from app.wallet.service import (
    create_settlement,
    create_wallet,
    credit_wallet,
    fail_settlement,
    reverse_settlement,
    settle_settlement,
)


async def test_settlement_created_pending_without_movement(wallet_user, session: AsyncSession):
    wallet, _ = await create_wallet(session, wallet_user.id)
    await credit_wallet(session, user_id=wallet_user.id, amount_kobo=100_000)
    settlement = await create_settlement(
        session, wallet_id=wallet.id, amount_kobo=30_000, description="payout"
    )
    assert settlement.status == "pending"
    assert (await wallet_balance(session, wallet.id)).ledger_balance == 100_000
    assert settlement.provider == "internal"


async def test_settle_moves_funds_to_pool(wallet_user, session: AsyncSession):
    wallet, _ = await create_wallet(session, wallet_user.id)
    await credit_wallet(session, user_id=wallet_user.id, amount_kobo=100_000)
    settlement = await create_settlement(session, wallet_id=wallet.id, amount_kobo=30_000)
    pool = await get_or_create_system_account(session, "pending_settlement")

    txn, created, after = await settle_settlement(session, settlement.id, correlation_id="s1")
    assert created is True
    assert after.status == "settled"
    assert txn.transaction_type == "settlement"
    assert (await wallet_balance(session, wallet.id)).ledger_balance == 70_000
    assert (await account_balance(session, pool.id)).ledger_balance == 30_000


async def test_settle_insufficient_funds_keeps_pending(wallet_user, session: AsyncSession):
    wallet, _ = await create_wallet(session, wallet_user.id)
    await credit_wallet(session, user_id=wallet_user.id, amount_kobo=10_000)
    settlement = await create_settlement(session, wallet_id=wallet.id, amount_kobo=50_000)
    with pytest.raises(InsufficientFunds):
        await settle_settlement(session, settlement.id)
    assert settlement.status == "pending"
    assert (await wallet_balance(session, wallet.id)).ledger_balance == 10_000


async def test_fail_settlement(wallet_user, session: AsyncSession):
    wallet, _ = await create_wallet(session, wallet_user.id)
    settlement = await create_settlement(session, wallet_id=wallet.id, amount_kobo=30_000)
    await fail_settlement(session, settlement.id, reason="provider rejected")
    assert settlement.status == "failed"
    assert settlement.failed_at is not None
    with pytest.raises(IllegalSettlementTransition):
        await fail_settlement(session, settlement.id, reason="again")


async def test_reverse_settled_settlement_restores_funds(wallet_user, session: AsyncSession):
    wallet, _ = await create_wallet(session, wallet_user.id)
    await credit_wallet(session, user_id=wallet_user.id, amount_kobo=100_000)
    settlement = await create_settlement(session, wallet_id=wallet.id, amount_kobo=30_000)
    await settle_settlement(session, settlement.id)
    pool = await get_or_create_system_account(session, "pending_settlement")

    reversal, after = await reverse_settlement(session, settlement.id, reason="wrong payout")
    assert after.status == "reversed"
    assert reversal.transaction_type == "reversal"
    assert (await wallet_balance(session, wallet.id)).ledger_balance == 100_000
    assert (await account_balance(session, pool.id)).ledger_balance == 0


async def test_reverse_pending_or_failed_settlement_rejected(wallet_user, session: AsyncSession):
    wallet, _ = await create_wallet(session, wallet_user.id)
    settlement = await create_settlement(session, wallet_id=wallet.id, amount_kobo=30_000)
    with pytest.raises(IllegalSettlementTransition):
        await reverse_settlement(session, settlement.id, reason="early")
    await fail_settlement(session, settlement.id, reason="no funds")
    with pytest.raises(IllegalSettlementTransition):
        await reverse_settlement(session, settlement.id, reason="still early")


async def test_duplicate_settlement_reference_rejected(wallet_user, session: AsyncSession):
    wallet, _ = await create_wallet(session, wallet_user.id)
    ref_id = uuid.uuid4()
    await create_settlement(
        session,
        wallet_id=wallet.id,
        amount_kobo=10_000,
        reference_type="circle",
        reference_id=ref_id,
    )
    with pytest.raises(DuplicateSettlementReference):
        await create_settlement(
            session,
            wallet_id=wallet.id,
            amount_kobo=10_000,
            reference_type="circle",
            reference_id=ref_id,
        )


async def test_settlement_for_missing_wallet_rejected(wallet_user, session: AsyncSession):
    from app.wallet.exceptions import WalletNotFound

    with pytest.raises(WalletNotFound):
        await create_settlement(session, wallet_id=uuid.uuid4(), amount_kobo=10_000)
