"""Hold lifecycle: encumbrance semantics, capture, releases, expiry."""

import uuid
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.wallet.balances import wallet_balance
from app.wallet.exceptions import (
    CurrencyMismatch,
    DuplicateHoldReference,
    IllegalHoldTransition,
    InsufficientFunds,
    WalletAccountClosed,
)
from app.wallet.models import LedgerAccount
from app.wallet.repository import get_or_create_system_account
from app.wallet.service import (
    cancel_hold,
    capture_hold,
    create_hold,
    create_wallet,
    credit_wallet,
    expire_hold,
    expire_stale_holds,
    release_hold,
)


async def test_hold_encumbers_without_ledger_movement(wallet_user, session: AsyncSession):
    wallet, _ = await create_wallet(session, wallet_user.id)
    await credit_wallet(session, user_id=wallet_user.id, amount_kobo=100_000)

    hold = await create_hold(
        session, wallet_id=wallet.id, amount_kobo=40_000, reason="payout reserve"
    )
    balance = await wallet_balance(session, wallet.id)
    assert balance.ledger_balance == 100_000  # NO ledger movement
    assert balance.held == 40_000
    assert balance.available == 60_000
    assert hold.status == "active"
    assert hold.expires_at is not None  # default TTL applied


async def test_hold_release_frees_available(wallet_user, session: AsyncSession):
    wallet, _ = await create_wallet(session, wallet_user.id)
    await credit_wallet(session, user_id=wallet_user.id, amount_kobo=100_000)
    hold = await create_hold(session, wallet_id=wallet.id, amount_kobo=40_000)
    await release_hold(session, hold.id)
    balance = await wallet_balance(session, wallet.id)
    assert balance.held == 0
    assert balance.available == 100_000
    assert hold.status == "released"
    assert hold.released_at is not None


async def test_capture_hold_moves_funds_to_destination(wallet_user, session: AsyncSession):
    wallet, _ = await create_wallet(session, wallet_user.id)
    await credit_wallet(session, user_id=wallet_user.id, amount_kobo=100_000)
    escrow = await get_or_create_system_account(session, "circle_escrow")

    hold = await create_hold(
        session, wallet_id=wallet.id, amount_kobo=40_000, reason="contribution"
    )
    txn, created, hold_after = await capture_hold(
        session, hold_id=hold.id, destination_account_id=escrow.id, correlation_id="cap-1"
    )
    assert created is True
    assert txn.transaction_type == "hold_capture"
    assert hold_after.status == "captured"
    assert hold_after.captured_at is not None

    balance = await wallet_balance(session, wallet.id)
    assert balance.ledger_balance == 60_000
    assert balance.held == 0
    assert balance.available == 60_000

    from app.wallet.balances import account_balance

    assert (await account_balance(session, escrow.id)).ledger_balance == 40_000


async def test_hold_duplicate_reference_rejected(wallet_user, session: AsyncSession):
    wallet, _ = await create_wallet(session, wallet_user.id)
    await credit_wallet(session, user_id=wallet_user.id, amount_kobo=100_000)
    ref_id = uuid.uuid4()
    await create_hold(
        session,
        wallet_id=wallet.id,
        amount_kobo=10_000,
        reference_type="circle",
        reference_id=ref_id,
    )
    with pytest.raises(DuplicateHoldReference):
        await create_hold(
            session,
            wallet_id=wallet.id,
            amount_kobo=10_000,
            reference_type="circle",
            reference_id=ref_id,
        )


async def test_hold_insufficient_funds(wallet_user, session: AsyncSession):
    wallet, _ = await create_wallet(session, wallet_user.id)
    await credit_wallet(session, user_id=wallet_user.id, amount_kobo=5_000)
    with pytest.raises(InsufficientFunds):
        await create_hold(session, wallet_id=wallet.id, amount_kobo=5_001)


async def test_capture_wrong_currency_rejected(wallet_user, session: AsyncSession):
    wallet, _ = await create_wallet(session, wallet_user.id)
    await credit_wallet(session, user_id=wallet_user.id, amount_kobo=100_000)
    usd = await get_or_create_system_account(session, "circle_escrow", "USD")
    hold = await create_hold(session, wallet_id=wallet.id, amount_kobo=10_000)
    with pytest.raises(CurrencyMismatch):
        await capture_hold(session, hold_id=hold.id, destination_account_id=usd.id)


async def test_capture_closed_destination_rejected(wallet_user, session: AsyncSession):
    from app.auth.service import register

    peer = await register(
        full_name="Closed Wallet Peer",
        phone=f"+23477{uuid.uuid4().hex[:9]}",
        email=f"peer{uuid.uuid4().hex[:8]}@example.com",
        pin="1234",
        ip_address=None,
        request_id=None,
        session=session,
    )
    peer_wallet, _ = await create_wallet(session, peer.id)
    closed_account = (
        (
            await session.execute(
                select(LedgerAccount).where(LedgerAccount.wallet_id == peer_wallet.id)
            )
        )
        .scalars()
        .first()
    )
    closed_account.status = "closed"
    session.add(closed_account)
    await session.flush()

    wallet, _ = await create_wallet(session, wallet_user.id)
    await credit_wallet(session, user_id=wallet_user.id, amount_kobo=100_000)
    hold = await create_hold(session, wallet_id=wallet.id, amount_kobo=10_000)
    with pytest.raises(WalletAccountClosed):
        await capture_hold(session, hold_id=hold.id, destination_account_id=closed_account.id)


async def test_capture_released_hold_rejected(wallet_user, session: AsyncSession):
    wallet, _ = await create_wallet(session, wallet_user.id)
    await credit_wallet(session, user_id=wallet_user.id, amount_kobo=100_000)
    hold = await create_hold(session, wallet_id=wallet.id, amount_kobo=10_000)
    await release_hold(session, hold.id)
    escrow = await get_or_create_system_account(session, "circle_escrow")
    with pytest.raises(IllegalHoldTransition):
        await capture_hold(session, hold_id=hold.id, destination_account_id=escrow.id)


async def test_hold_terminal_transitions_are_final(wallet_user, session: AsyncSession):
    wallet, _ = await create_wallet(session, wallet_user.id)
    await credit_wallet(session, user_id=wallet_user.id, amount_kobo=100_000)
    hold = await create_hold(session, wallet_id=wallet.id, amount_kobo=10_000)
    await release_hold(session, hold.id)
    with pytest.raises(IllegalHoldTransition):
        await expire_hold(session, hold.id)
    with pytest.raises(IllegalHoldTransition):
        await cancel_hold(session, hold.id)


async def test_expire_hold_marks_expired(wallet_user, session: AsyncSession):
    wallet, _ = await create_wallet(session, wallet_user.id)
    await credit_wallet(session, user_id=wallet_user.id, amount_kobo=100_000)
    hold = await create_hold(session, wallet_id=wallet.id, amount_kobo=10_000)
    await expire_hold(session, hold.id)
    assert hold.status == "expired"
    assert hold.expired_at is not None
    assert (await wallet_balance(session, wallet.id)).held == 0


async def test_cancel_hold_releases_available(wallet_user, session: AsyncSession):
    wallet, _ = await create_wallet(session, wallet_user.id)
    await credit_wallet(session, user_id=wallet_user.id, amount_kobo=100_000)
    hold = await create_hold(session, wallet_id=wallet.id, amount_kobo=10_000, reason="abandoned")
    await cancel_hold(session, hold.id)
    assert hold.status == "cancelled"
    assert (await wallet_balance(session, wallet.id)).available == 100_000


async def test_expire_stale_holds_only_expired_ones(wallet_user, session: AsyncSession):
    wallet, _ = await create_wallet(session, wallet_user.id)
    await credit_wallet(session, user_id=wallet_user.id, amount_kobo=100_000)
    soon = datetime.now(timezone.utc) - timedelta(minutes=1)
    later = datetime.now(timezone.utc) + timedelta(days=10)
    stale = await create_hold(session, wallet_id=wallet.id, amount_kobo=10_000, expires_at=soon)
    fresh = await create_hold(session, wallet_id=wallet.id, amount_kobo=20_000, expires_at=later)
    count = await expire_stale_holds(session)
    assert count == 1
    assert stale.status == "expired"
    assert fresh.status == "active"
