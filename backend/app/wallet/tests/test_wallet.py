"""Wallet lifecycle + money movement (credit, debit, transfer, adjustments)."""

import uuid

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.trust.models import OutboxEvent
from app.wallet import service as wallet_service
from app.wallet.balances import wallet_balance
from app.wallet.exceptions import (
    AdministrativeReasonRequired,
    IdempotencyConflict,
    InsufficientFunds,
    UnauthorizedAdministrativeAction,
    WalletLockedError,
    WalletNotFound,
)
from app.wallet.models import WalletAudit
from app.wallet.service import (
    admin_adjust_wallet,
    close_wallet,
    create_wallet,
    credit_wallet,
    debit_wallet,
    freeze_wallet,
    restore_wallet,
    suspend_wallet,
    transfer_wallet,
)


async def _outbox_types(session: AsyncSession) -> list[str]:
    result = await session.execute(select(OutboxEvent.event_type).order_by(OutboxEvent.enqueued_at))
    return list(result.scalars().all())


# ------------------------------------------------------------------ creation


async def test_create_wallet_creates_wallet_and_account(wallet_user, session: AsyncSession):
    wallet, created = await create_wallet(session, wallet_user.id)
    assert created is True
    assert wallet.status == "active"
    assert wallet.currency == "NGN"
    from app.wallet.repository import get_user_account

    account = await get_user_account(session, wallet.id)
    assert account is not None
    assert account.account_type == "user_wallet"

    audits = (await session.execute(select(WalletAudit))).scalars().all()
    assert any(a.action == "wallet.created" for a in audits)
    assert "wallet.created.v1" in await _outbox_types(session)


async def test_create_wallet_is_idempotent(wallet_user, session: AsyncSession):
    first, created_first = await create_wallet(session, wallet_user.id)
    second, created_again = await create_wallet(session, wallet_user.id)
    assert created_first is True
    assert created_again is False
    assert second.id == first.id


async def test_wallet_audit_correlation_recorded(wallet_user, session: AsyncSession):
    await create_wallet(session, wallet_user.id, correlation_id="corr-xyz")
    audits = (await session.execute(select(WalletAudit))).scalars().all()
    assert any(a.correlation_id == "corr-xyz" for a in audits)


# ------------------------------------------------------------------- credit


async def test_credit_wallet_increases_balance(wallet_user, session: AsyncSession):
    await create_wallet(session, wallet_user.id)
    txn, created = await credit_wallet(
        session, user_id=wallet_user.id, amount_kobo=50_000, description="funding"
    )
    assert created is True
    assert txn.transaction_type == "wallet_credit"
    balance = await wallet_balance(
        session, (await wallet_service.get_default_wallet(session, wallet_user.id)).id
    )
    assert balance.ledger_balance == 50_000
    events = await _outbox_types(session)
    assert "wallet.credited.v1" in events
    assert "transaction.posted.v1" in events


async def test_credit_wallet_idempotent_replay(wallet_user, session: AsyncSession):
    await create_wallet(session, wallet_user.id)
    key = f"credit-{uuid.uuid4()}"
    txn1, c1 = await credit_wallet(
        session, user_id=wallet_user.id, amount_kobo=50_000, idempotency_key=key
    )
    txn2, c2 = await credit_wallet(
        session, user_id=wallet_user.id, amount_kobo=50_000, idempotency_key=key
    )
    assert c1 is True
    assert c2 is False
    assert txn1.id == txn2.id
    wallet = await wallet_service.get_default_wallet(session, wallet_user.id)
    assert (await wallet_balance(session, wallet.id)).ledger_balance == 50_000


async def test_credit_mismatched_key_conflicts(wallet_user, session: AsyncSession):
    await create_wallet(session, wallet_user.id)
    key = f"credit-{uuid.uuid4()}"
    await credit_wallet(session, user_id=wallet_user.id, amount_kobo=50_000, idempotency_key=key)
    with pytest.raises(IdempotencyConflict):
        await credit_wallet(
            session, user_id=wallet_user.id, amount_kobo=99_999, idempotency_key=key
        )


async def test_credit_missing_wallet_raises(wallet_user, session: AsyncSession):
    with pytest.raises(WalletNotFound):
        await credit_wallet(session, user_id=wallet_user.id, amount_kobo=100)


# -------------------------------------------------------------------- debit


async def test_debit_wallet_decreases_balance(wallet_user, session: AsyncSession):
    await create_wallet(session, wallet_user.id)
    await credit_wallet(session, user_id=wallet_user.id, amount_kobo=100_000)
    txn, created = await debit_wallet(session, user_id=wallet_user.id, amount_kobo=40_000)
    assert created is True
    assert txn.transaction_type == "wallet_debit"
    wallet = await wallet_service.get_default_wallet(session, wallet_user.id)
    assert (await wallet_balance(session, wallet.id)).ledger_balance == 60_000
    assert "wallet.debited.v1" in await _outbox_types(session)


async def test_debit_insufficient_funds(wallet_user, session: AsyncSession):
    await create_wallet(session, wallet_user.id)
    await credit_wallet(session, user_id=wallet_user.id, amount_kobo=100)
    with pytest.raises(InsufficientFunds):
        await debit_wallet(session, user_id=wallet_user.id, amount_kobo=101)


async def test_debit_zero_balance(wallet_user, session: AsyncSession):
    await create_wallet(session, wallet_user.id)
    with pytest.raises(InsufficientFunds):
        await debit_wallet(session, user_id=wallet_user.id, amount_kobo=1)


# ---------------------------------------------------------------- transfer


async def test_transfer_between_wallets(wallet_pair, session: AsyncSession):
    source, dest = wallet_pair["source"], wallet_pair["dest"]
    await create_wallet(session, source.id)
    await create_wallet(session, dest.id)
    await credit_wallet(session, user_id=source.id, amount_kobo=80_000)

    txn, created = await transfer_wallet(
        session, from_user_id=source.id, to_user_id=dest.id, amount_kobo=25_000
    )
    assert created is True
    assert txn.transaction_type == "internal_transfer"

    source_wallet = await wallet_service.get_default_wallet(session, source.id)
    dest_wallet = await wallet_service.get_default_wallet(session, dest.id)
    assert (await wallet_balance(session, source_wallet.id)).ledger_balance == 55_000
    assert (await wallet_balance(session, dest_wallet.id)).ledger_balance == 25_000


async def test_transfer_insufficient_source(wallet_pair, session: AsyncSession):
    source, dest = wallet_pair["source"], wallet_pair["dest"]
    await create_wallet(session, source.id)
    await create_wallet(session, dest.id)
    await credit_wallet(session, user_id=source.id, amount_kobo=100)
    with pytest.raises(InsufficientFunds):
        await transfer_wallet(session, from_user_id=source.id, to_user_id=dest.id, amount_kobo=101)


# ------------------------------------------------------------ wallet status


async def test_freeze_blocks_movement_restore_reopens(wallet_user, session: AsyncSession):
    await create_wallet(session, wallet_user.id)
    await credit_wallet(session, user_id=wallet_user.id, amount_kobo=50_000)
    wallet = await wallet_service.get_default_wallet(session, wallet_user.id)

    await freeze_wallet(session, wallet.id, actor_user_id=wallet_user.id, reason="fraud review")
    from app.wallet.exceptions import WalletNotActive

    with pytest.raises(WalletNotActive):
        await debit_wallet(session, user_id=wallet_user.id, amount_kobo=10)
    with pytest.raises(WalletNotActive):
        await credit_wallet(session, user_id=wallet_user.id, amount_kobo=10)

    await restore_wallet(session, wallet.id, actor_user_id=wallet_user.id, reason="cleared")
    await debit_wallet(session, user_id=wallet_user.id, amount_kobo=10)
    assert (await wallet_balance(session, wallet.id)).ledger_balance == 49_990


async def test_freeze_requires_reason_and_actor(wallet_user, session: AsyncSession):
    wallet, _ = await create_wallet(session, wallet_user.id)
    with pytest.raises(AdministrativeReasonRequired):
        await freeze_wallet(session, wallet.id, actor_user_id=wallet_user.id, reason="")
    with pytest.raises(AdministrativeReasonRequired):
        await suspend_wallet(session, wallet.id, actor_user_id=wallet_user.id, reason=" ")
    with pytest.raises(AdministrativeReasonRequired):
        await close_wallet(session, wallet.id, actor_user_id=wallet_user.id, reason="")


async def test_illegal_wallet_transition_rejected(wallet_user, session: AsyncSession):
    wallet, _ = await create_wallet(session, wallet_user.id)
    await close_wallet(session, wallet.id, actor_user_id=wallet_user.id, reason="user request")
    with pytest.raises(WalletLockedError):
        await freeze_wallet(session, wallet.id, actor_user_id=wallet_user.id, reason="too late")


async def test_closed_wallet_blocks_holds_and_settlements(wallet_user, session: AsyncSession):
    wallet, _ = await create_wallet(session, wallet_user.id)
    await credit_wallet(session, user_id=wallet_user.id, amount_kobo=10_000)
    await close_wallet(session, wallet.id, actor_user_id=wallet_user.id, reason="leaving")
    from app.wallet.exceptions import WalletNotActive

    with pytest.raises(WalletNotActive):
        await wallet_service.create_hold(session, wallet_id=wallet.id, amount_kobo=100)


# ------------------------------------------------------- admin adjustment


async def test_admin_adjustment_credit_legs(wallet_user, session: AsyncSession):
    await create_wallet(session, wallet_user.id)
    txn, created = await admin_adjust_wallet(
        session,
        user_id=wallet_user.id,
        amount_kobo=7_500,
        reason="compensation",
        actor_user_id=wallet_user.id,
        correlation_id="adj-1",
    )
    assert created is True
    assert txn.transaction_type == "adjustment"
    wallet = await wallet_service.get_default_wallet(session, wallet_user.id)
    assert (await wallet_balance(session, wallet.id)).ledger_balance == 7_500
    audits = (await session.execute(select(WalletAudit))).scalars().all()
    assert any(a.action == "wallet.adjustment" and a.reason == "compensation" for a in audits)


async def test_admin_adjustment_debit_legs(wallet_user, session: AsyncSession):
    await create_wallet(session, wallet_user.id)
    await credit_wallet(session, user_id=wallet_user.id, amount_kobo=20_000)
    await admin_adjust_wallet(
        session,
        user_id=wallet_user.id,
        amount_kobo=-5_000,
        reason="overpayment refund",
        actor_user_id=wallet_user.id,
    )
    wallet = await wallet_service.get_default_wallet(session, wallet_user.id)
    assert (await wallet_balance(session, wallet.id)).ledger_balance == 15_000


async def test_admin_adjustment_requires_reason_and_actor(wallet_user, session: AsyncSession):
    await create_wallet(session, wallet_user.id)
    with pytest.raises(AdministrativeReasonRequired):
        await admin_adjust_wallet(
            session,
            user_id=wallet_user.id,
            amount_kobo=100,
            reason="",
            actor_user_id=wallet_user.id,
        )
    with pytest.raises(UnauthorizedAdministrativeAction):
        await admin_adjust_wallet(
            session, user_id=wallet_user.id, amount_kobo=100, reason="x", actor_user_id=None
        )


async def test_admin_debit_insufficient_balance(wallet_user, session: AsyncSession):
    await create_wallet(session, wallet_user.id)
    with pytest.raises(InsufficientFunds):
        await admin_adjust_wallet(
            session,
            user_id=wallet_user.id,
            amount_kobo=-100,
            reason="clawback",
            actor_user_id=wallet_user.id,
        )
