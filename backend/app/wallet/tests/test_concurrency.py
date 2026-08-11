"""Real-PostgreSQL concurrency: the FOR UPDATE funds gate must serialize
overspend attempts across separate sessions."""

import asyncio
import uuid


from app.auth.service import register
from app.db.base import async_session_factory
from app.wallet.exceptions import InsufficientFunds
from app.wallet.service import create_wallet, credit_wallet, debit_wallet

AMOUNT = 30_000


async def _new_user() -> uuid.UUID:
    async with async_session_factory() as session:
        user = await register(
            full_name="Concurrency Tester",
            phone=f"+23490{uuid.uuid4().hex[:9]}",
            email=f"conc{uuid.uuid4().hex[:8]}@example.com",
            pin="1234",
            ip_address=None,
            request_id=None,
            session=session,
        )
        await session.commit()
        return user.id


async def _fund(user_id: uuid.UUID, amount_kobo: int) -> None:
    async with async_session_factory() as session:
        await create_wallet(session, user_id)
        await credit_wallet(session, user_id=user_id, amount_kobo=amount_kobo)
        await session.commit()


async def _spend(user_id: uuid.UUID, amount_kobo: int = AMOUNT) -> bool:
    async with async_session_factory() as session:
        try:
            await debit_wallet(session, user_id=user_id, amount_kobo=amount_kobo)
            await session.commit()
            return True
        except InsufficientFunds:
            return False


async def _get_balance(user_id: uuid.UUID) -> int:
    from app.wallet.balances import wallet_balance
    from app.wallet.repository import get_default_wallet

    async with async_session_factory() as session:
        wallet = await get_default_wallet(session, user_id)
        balance = await wallet_balance(session, wallet.id)
        await session.rollback()
        return balance.ledger_balance


async def test_parallel_debits_cannot_overspend():
    """5 race for 3 slots of 30k in a 100k wallet: exactly 3 win."""
    user_id = await _new_user()
    await _fund(user_id, 100_000)

    results = await asyncio.gather(*[_spend(user_id) for _ in range(5)])
    assert results.count(True) == 3
    assert results.count(False) == 2
    assert await _get_balance(user_id) == 10_000


async def test_parallel_credit_and_debit_net_zero():
    """Concurrent credit+debit pairs serialize cleanly: net effect zero."""
    user_id = await _new_user()
    await _fund(user_id, 100)

    async def _pair():
        async with async_session_factory() as session:
            await credit_wallet(session, user_id=user_id, amount_kobo=10_000)
            await debit_wallet(session, user_id=user_id, amount_kobo=10_000)
            await session.commit()

    await asyncio.gather(*[_pair() for _ in range(10)])
    assert await _get_balance(user_id) == 100


async def test_hold_vs_debit_race_exactly_one_winner():
    """Hold(60k) racing debit(60k) against 100k: exactly one succeeds."""
    user_id = await _new_user()
    await _fund(user_id, 100_000)

    async def _hold():
        from app.wallet.repository import get_default_wallet
        from app.wallet.service import create_hold

        async with async_session_factory() as session:
            wallet = await get_default_wallet(session, user_id)
            try:
                await create_hold(session, wallet_id=wallet.id, amount_kobo=60_000)
                await session.commit()
                return True
            except InsufficientFunds:
                return False

    results = await asyncio.gather(_hold(), _spend(user_id, 60_000))
    assert results.count(True) == 1

    from app.wallet.repository import get_default_wallet
    from app.wallet.balances import wallet_balance

    async with async_session_factory() as session:
        wallet = await get_default_wallet(session, user_id)
        balance = await wallet_balance(session, wallet.id)
        if results[0] is True:  # hold won the race
            assert balance.ledger_balance == 100_000
            assert balance.held == 60_000
        else:  # debit won the race
            assert balance.ledger_balance == 40_000
            assert balance.held == 0
        assert balance.available >= 0


async def test_parallel_idempotent_credits_produce_one_transaction():
    """Same idempotency key submitted concurrently credits exactly once."""
    user_id = await _new_user()
    key = f"race-{uuid.uuid4()}"
    async with async_session_factory() as session:
        await create_wallet(session, user_id)
        await session.commit()

    async def _credit_once():
        async with async_session_factory() as session:
            _, created = await credit_wallet(
                session, user_id=user_id, amount_kobo=50_000, idempotency_key=key
            )
            await session.commit()
            return created

    results = await asyncio.gather(*[_credit_once() for _ in range(6)])
    assert results.count(True) == 1
    assert results.count(False) == 5
    assert await _get_balance(user_id) == 50_000
