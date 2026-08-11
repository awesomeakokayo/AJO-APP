"""Reconciliation & financial integrity checks.

Entirely read-only: these functions inspect the ledger, holds and
settlements and return structured findings. They never mutate state — a
reconciliation that finds a problem reports it instead of "fixing" the
ledger, because the ledger is immutable by design and corrections must go
through compensating transactions in the service layer.

Invariants verified:

    * every transaction's debit legs sum to its credit legs
    * every entry has a positive amount, valid type and matching currency
    * every account's entries share its currency
    * a wallet's active holds never exceed its ledger balance
    * no user wallet's available balance is negative
    * globally, the entire ledger nets to zero (sum of credits == sum of debits)
"""

from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.wallet.constants import (
    ENTRY_CREDIT,
    ENTRY_DEBIT,
    ENTRY_TYPES,
    ENCUMBRING_HOLD_STATUSES,
    TXN_POSTED,
    TXN_STATUSES,
    TXN_TYPES,
)
from app.wallet.models import Hold, LedgerAccount, LedgerEntry, Settlement, Transaction, Wallet

LEVEL_ERROR = "error"
LEVEL_WARNING = "warning"
LEVEL_INFO = "info"


@dataclass(frozen=True)
class Finding:
    """A single reconciliation observation (error, warning or info)."""

    severity: str
    scope: str
    ref_id: UUID | None
    message: str

    @property
    def is_error(self) -> bool:
        return self.severity == LEVEL_ERROR


def _error(scope: str, ref_id: UUID | None, message: str) -> Finding:
    return Finding(LEVEL_ERROR, scope, ref_id, message)


def _warning(scope: str, ref_id: UUID | None, message: str) -> Finding:
    return Finding(LEVEL_WARNING, scope, ref_id, message)


# --------------------------------------------------------- transaction level


async def reconcile_transaction(session: AsyncSession, transaction_id: UUID) -> list[Finding]:
    findings: list[Finding] = []
    txn = await session.get(Transaction, transaction_id)
    if txn is None:
        return [_error("transaction", transaction_id, "Transaction row is missing")]
    if txn.transaction_type not in TXN_TYPES:
        findings.append(
            _error("transaction", txn.id, f"Unknown transaction type: {txn.transaction_type}")
        )
    if txn.status not in TXN_STATUSES:
        findings.append(_error("transaction", txn.id, f"Unknown transaction status: {txn.status}"))

    result = await session.execute(select(LedgerEntry).where(LedgerEntry.transaction_id == txn.id))
    legs = list(result.scalars().all())
    if not legs:
        if txn.status != TXN_POSTED:
            return findings
        findings.append(_error("transaction", txn.id, "Posted transaction has no ledger entries"))
        return findings

    debits = credits = 0
    for leg in legs:
        if leg.entry_type not in ENTRY_TYPES:
            findings.append(_error("entry", leg.id, f"Invalid entry type: {leg.entry_type}"))
        if leg.amount < 1:
            findings.append(_error("entry", leg.id, f"Non-positive entry amount: {leg.amount}"))
        if leg.currency != txn.currency:
            findings.append(
                _error(
                    "entry", leg.id, f"Entry currency {leg.currency} != transaction {txn.currency}"
                )
            )
        if leg.entry_type == ENTRY_CREDIT:
            credits += leg.amount
        elif leg.entry_type == ENTRY_DEBIT:
            debits += leg.amount

    if debits != credits:
        findings.append(
            _error("transaction", txn.id, f"Unbalanced legs: debits {debits} != credits {credits}")
        )
    return findings


# ------------------------------------------------------------- account level


async def reconcile_account(session: AsyncSession, account_id: UUID) -> list[Finding]:
    findings: list[Finding] = []
    account = await session.get(LedgerAccount, account_id)
    if account is None:
        return [_error("account", account_id, "Ledger account row is missing")]

    result = await session.execute(
        select(LedgerEntry).where(LedgerEntry.ledger_account_id == account_id)
    )
    credits = debits = 0
    for leg in result.scalars().all():
        if leg.currency != account.currency:
            findings.append(
                _error(
                    "entry", leg.id, f"Entry currency {leg.currency} != account {account.currency}"
                )
            )
        if leg.amount < 1:
            findings.append(_error("entry", leg.id, f"Non-positive entry amount: {leg.amount}"))
        if leg.entry_type == ENTRY_CREDIT:
            credits += leg.amount
        elif leg.entry_type == ENTRY_DEBIT:
            debits += leg.amount
    return findings


# -------------------------------------------------------------- wallet level


async def reconcile_wallet(session: AsyncSession, wallet_id: UUID) -> list[Finding]:
    findings: list[Finding] = []
    wallet = await session.get(Wallet, wallet_id)
    if wallet is None:
        return [_error("wallet", wallet_id, "Wallet row is missing")]

    accounts = (
        (await session.execute(select(LedgerAccount).where(LedgerAccount.wallet_id == wallet_id)))
        .scalars()
        .all()
    )
    ledger = 0
    for account in accounts:
        findings.extend(await reconcile_account(session, account.id))
        account_sum = await session.execute(
            select(
                func.coalesce(
                    func.sum(LedgerEntry.amount).filter(LedgerEntry.entry_type == ENTRY_CREDIT), 0
                )
                - func.coalesce(
                    func.sum(LedgerEntry.amount).filter(LedgerEntry.entry_type == ENTRY_DEBIT), 0
                )
            ).where(LedgerEntry.ledger_account_id == account.id)
        )
        ledger += int(account_sum.scalar() or 0)

    held = await session.execute(
        select(func.coalesce(func.sum(Hold.amount), 0)).where(
            Hold.wallet_id == wallet_id, Hold.status.in_(ENCUMBRING_HOLD_STATUSES)
        )
    )
    held_total = int(held.scalar() or 0)
    if held_total > ledger:
        findings.append(
            _error("wallet", wallet_id, f"Active holds {held_total} exceed ledger balance {ledger}")
        )
    if held_total > 0:
        findings.append(
            _warning("wallet", wallet_id, f"Wallet carries {held_total} in active holds")
        )
    if ledger < 0:
        findings.append(_error("wallet", wallet_id, f"Ledger balance is negative: {ledger}"))
    if not accounts:
        findings.append(_error("wallet", wallet_id, "Wallet has no ledger accounts"))
    return findings


# --------------------------------------------------------------- system level


async def reconcile_all(session: AsyncSession) -> list[Finding]:
    """Scan every transaction, account and wallet (audit-grade sweep)."""
    findings: list[Finding] = []
    transactions = (await session.execute(select(Transaction.id))).scalars().all()
    for txn_id in transactions:
        findings.extend(await reconcile_transaction(session, txn_id))

    accounts = (await session.execute(select(LedgerAccount.id))).scalars().all()
    for account_id in accounts:
        findings.extend(await reconcile_account(session, account_id))

    wallets = (await session.execute(select(Wallet.id))).scalars().all()
    for wallet_id in wallets:
        findings.extend(await reconcile_wallet(session, wallet_id))
    return findings


# --------------------------------------------------------------- report


async def financial_integrity_report(session: AsyncSession, wallet_id: UUID | None = None) -> dict:
    """Summary report of ledger health; errors must be zero before new code lands."""
    credits = int(
        (
            await session.execute(
                select(func.coalesce(func.sum(LedgerEntry.amount), 0)).where(
                    LedgerEntry.entry_type == ENTRY_CREDIT
                )
            )
        ).scalar()
        or 0
    )
    debits = int(
        (
            await session.execute(
                select(func.coalesce(func.sum(LedgerEntry.amount), 0)).where(
                    LedgerEntry.entry_type == ENTRY_DEBIT
                )
            )
        ).scalar()
        or 0
    )

    findings = (
        await reconcile_wallet(session, wallet_id) if wallet_id else await reconcile_all(session)
    )
    by_status = {}

    if wallet_id:
        txn_ids = (
            (
                await session.execute(
                    select(LedgerEntry.transaction_id)
                    .join(LedgerAccount, LedgerAccount.id == LedgerEntry.ledger_account_id)
                    .where(LedgerAccount.wallet_id == wallet_id)
                )
            )
            .scalars()
            .all()
        )
    else:
        txn_ids = (await session.execute(select(Transaction.id))).scalars().all()

    for txn_id in set(txn_ids):
        txn = await session.get(Transaction, txn_id)
        if txn is not None:
            by_status.setdefault(txn.status, 0)
            by_status[txn.status] += 1

    holds_sum = select(func.coalesce(func.sum(Hold.amount), 0))
    if wallet_id:
        holds_sum = holds_sum.where(Hold.wallet_id == wallet_id)

    return {
        "wallet_id": str(wallet_id) if wallet_id else None,
        "ledger_credits_total": credits,
        "ledger_debits_total": debits,
        "global_net_is_zero": credits == debits,
        "transactions_by_status": by_status,
        "findings": [
            {
                "severity": f.severity,
                "scope": f.scope,
                "ref_id": str(f.ref_id) if f.ref_id else None,
                "message": f.message,
            }
            for f in findings
        ],
        "error_count": sum(1 for f in findings if f.is_error),
        "warning_count": sum(1 for f in findings if f.severity == LEVEL_WARNING),
        "info_count": sum(1 for f in findings if f.severity == LEVEL_INFO),
        "holds": int((await session.execute(holds_sum)).scalar() or 0),
        "settlements": {
            status: count
            for status, count in (
                await session.execute(
                    select(Settlement.status, func.count(Settlement.id)).group_by(Settlement.status)
                )
            ).all()
        },
    }
