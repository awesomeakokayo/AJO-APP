"""Reconciliation & financial integrity: happy paths report zero errors and
planted anomalies are detected (detector is read-only, never mutates)."""

import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

import pytest

from app.wallet.exceptions import InvalidAmount
from app.wallet.ledger import PostingEntry, post_transaction
from app.wallet.models import Hold, LedgerAccount, LedgerEntry, Transaction
from app.wallet.reconciliation import (
    financial_integrity_report,
    reconcile_account,
    reconcile_all,
    reconcile_transaction,
    reconcile_wallet,
)
from app.wallet.service import (
    create_hold,
    create_settlement,
    create_wallet,
    credit_wallet,
    debit_wallet,
    settle_settlement,
    reverse_settlement,
    reverse_transaction,
)


async def _happy_path(wallet_user, session: AsyncSession):
    wallet, _ = await create_wallet(session, wallet_user.id)
    await credit_wallet(session, user_id=wallet_user.id, amount_kobo=100_000)
    hold = await create_hold(session, wallet_id=wallet.id, amount_kobo=20_000, reason="escrow")
    return wallet, hold


async def test_happy_path_report_is_clean(wallet_user, session: AsyncSession):
    wallet, hold = await _happy_path(wallet_user, session)
    report = await financial_integrity_report(session, wallet_id=wallet.id)
    assert report["error_count"] == 0
    assert report["global_net_is_zero"] is True
    assert report["ledger_credits_total"] == report["ledger_debits_total"]
    assert report["holds"] == 20_000
    assert report["transactions_by_status"].get("posted", 0) >= 1

    findings = await reconcile_wallet(session, wallet.id)
    assert not any(f.is_error for f in findings)


async def test_reconcile_all_clean_after_reversals_and_settlements(
    wallet_user, session: AsyncSession
):
    wallet, _ = await _happy_path(wallet_user, session)
    txn, _ = await debit_wallet(session, user_id=wallet_user.id, amount_kobo=10_000)
    await reverse_transaction(session, txn.id, reason="test")
    settlement = await create_settlement(session, wallet_id=wallet.id, amount_kobo=15_000)
    await settle_settlement(session, settlement.id)
    await reverse_settlement(session, settlement.id, reason="test")

    findings = await reconcile_all(session)
    assert not any(f.is_error for f in findings)
    report = await financial_integrity_report(session)
    assert report["error_count"] == 0
    assert report["global_net_is_zero"] is True


async def test_unbalanced_planted_transaction_detected(wallet_user, session: AsyncSession):
    wallet, _ = await _happy_path(wallet_user, session)
    account = (
        (await session.execute(select(LedgerAccount).where(LedgerAccount.wallet_id == wallet.id)))
        .scalars()
        .first()
    )

    txn = Transaction(
        transaction_type="wallet_credit",
        status="posted",
        currency="NGN",
        posted_at=None,
    )
    session.add(txn)
    await session.flush()
    session.add(
        LedgerEntry(
            transaction_id=txn.id,
            ledger_account_id=account.id,
            entry_type="debit",
            amount=99_999,
            currency="NGN",
        )
    )
    await session.flush()

    findings = await reconcile_transaction(session, txn.id)
    assert any(f.is_error and "Unbalanced" in f.message for f in findings)
    report = await financial_integrity_report(session)
    assert report["error_count"] >= 1
    assert report["global_net_is_zero"] is False


async def test_oversized_hold_detected(wallet_user, session: AsyncSession):
    wallet, _ = await _happy_path(wallet_user, session)
    session.add(
        Hold(
            wallet_id=wallet.id,
            ledger_account_id=(
                await session.execute(
                    select(LedgerAccount).where(LedgerAccount.wallet_id == wallet.id)
                )
            )
            .scalars()
            .first()
            .id,
            amount=10_000_000,
            currency="NGN",
            status="active",
        )
    )
    await session.flush()

    findings = await reconcile_wallet(session, wallet.id)
    assert any(f.is_error and "exceed" in f.message for f in findings)


async def test_non_positive_entry_detected(wallet_user, session: AsyncSession):
    wallet, _ = await _happy_path(wallet_user, session)
    account = (
        (await session.execute(select(LedgerAccount).where(LedgerAccount.wallet_id == wallet.id)))
        .scalars()
        .first()
    )

    with pytest.raises(InvalidAmount, match="positive integer"):
        await post_transaction(
            session,
            transaction_type="wallet_credit",
            currency="NGN",
            entries=[
                PostingEntry(account.id, "debit", 0),
                PostingEntry(account.id, "credit", 0),
            ],
        )
    with pytest.raises(InvalidAmount, match="positive integer"):
        await post_transaction(
            session,
            transaction_type="wallet_credit",
            currency="NGN",
            entries=[
                PostingEntry(account.id, "debit", -1),
                PostingEntry(account.id, "credit", -1),
            ],
        )


async def test_wallet_without_accounts_detected(wallet_user, session: AsyncSession):
    wallet, _ = await create_wallet(session, wallet_user.id)
    from app.wallet.models import LedgerAccount as LA

    for account in (
        (await session.execute(select(LA).where(LA.wallet_id == wallet.id))).scalars().all()
    ):
        await session.delete(account)
    await session.flush()

    findings = await reconcile_wallet(session, wallet.id)
    assert any(f.is_error and "no ledger accounts" in f.message for f in findings)


async def test_account_level_reconciliation(wallet_user, session: AsyncSession):
    wallet, _ = await _happy_path(wallet_user, session)
    account = (
        (await session.execute(select(LedgerAccount).where(LedgerAccount.wallet_id == wallet.id)))
        .scalars()
        .first()
    )
    findings = await reconcile_account(session, account.id)
    assert not any(f.is_error for f in findings)


async def test_missing_transaction_reported(wallet_user, session: AsyncSession):
    findings = await reconcile_transaction(session, uuid.uuid4())
    assert any(f.is_error for f in findings)
