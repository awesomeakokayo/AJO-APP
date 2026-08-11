"""Balance derivation semantics: ledger, held, available."""

from sqlalchemy.ext.asyncio import AsyncSession

from app.wallet.balances import account_balance, held_balance, wallet_balance
from app.wallet.service import create_hold, create_wallet, debit_wallet, credit_wallet


async def test_new_wallet_balance_is_zero(wallet_user, session: AsyncSession):
    wallet, _ = await create_wallet(session, wallet_user.id)
    balance = await wallet_balance(session, wallet.id)
    assert balance.ledger_balance == 0
    assert balance.held == 0
    assert balance.available == 0


async def test_credit_hold_debit_progression(wallet_user, session: AsyncSession):
    wallet, _ = await create_wallet(session, wallet_user.id)
    await credit_wallet(session, user_id=wallet_user.id, amount_kobo=100_000)
    assert (await wallet_balance(session, wallet.id)).available == 100_000

    await create_hold(session, wallet_id=wallet.id, amount_kobo=30_000)
    balance = await wallet_balance(session, wallet.id)
    assert balance.ledger_balance == 100_000
    assert balance.held == 30_000
    assert balance.available == 70_000

    await debit_wallet(session, user_id=wallet_user.id, amount_kobo=20_000)
    balance = await wallet_balance(session, wallet.id)
    assert balance.ledger_balance == 80_000
    assert balance.held == 30_000
    assert balance.available == 50_000


async def test_account_balance_reflects_entries(wallet_user, session: AsyncSession):
    wallet, _ = await create_wallet(session, wallet_user.id)
    await credit_wallet(session, user_id=wallet_user.id, amount_kobo=50_000)
    accounts = (await wallet_balance(session, wallet.id)).ledger_balance
    assert accounts == 50_000

    from app.wallet.repository import get_user_account

    account = await get_user_account(session, wallet.id)
    assert (await account_balance(session, account.id)).ledger_balance == 50_000


async def test_held_balance_counts_only_active_holds(wallet_user, session: AsyncSession):
    wallet, _ = await create_wallet(session, wallet_user.id)
    await credit_wallet(session, user_id=wallet_user.id, amount_kobo=100_000)
    hold = await create_hold(session, wallet_id=wallet.id, amount_kobo=10_000)
    assert await held_balance(session, wallet.id) == 10_000

    from app.wallet.service import release_hold

    await release_hold(session, hold.id)
    assert await held_balance(session, wallet.id) == 0
