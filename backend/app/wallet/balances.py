"""Balance derivation: the only sanctioned source of wallet balances.

The wallet table stores NO balance column. Every balance figure is computed
from the immutable ledger (credits - debits per ledger account) minus active
holds. This service is intentionally read-only and free of locks: callers that
need serializable money movement take row locks before calling these sums in
the same transaction (see app.wallet.service).
"""

from dataclasses import dataclass, field
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.wallet.constants import ENTRY_CREDIT, ENTRY_DEBIT, ENCUMBRING_HOLD_STATUSES
from app.wallet.exceptions import WalletNotFound
from app.wallet.models import Hold, LedgerAccount, LedgerEntry, Wallet

ZERO = 0


@dataclass(frozen=True)
class AccountBalance:
    """Balance of a single ledger account, in minor units (kobo)."""

    ledger_account_id: UUID
    currency: str
    ledger_balance: int
    held: int = 0
    available: int = field(init=False)

    def __post_init__(self) -> None:
        object.__setattr__(self, "available", self.ledger_balance - self.held)


@dataclass(frozen=True)
class WalletBalance:
    """Aggregate balance for a wallet across its ledger accounts."""

    wallet_id: UUID
    currency: str
    ledger_balance: int
    held: int
    available: int = field(init=False)

    def __post_init__(self) -> None:
        object.__setattr__(self, "available", self.ledger_balance - self.held)


async def account_balance(
    session: AsyncSession, ledger_account_id: UUID, *, held: int = 0
) -> AccountBalance:
    """Meaning of `held`: caller-provided hold sum for that account, if any."""
    result = await session.execute(
        select(
            func.coalesce(
                func.sum(LedgerEntry.amount).filter(LedgerEntry.entry_type == ENTRY_CREDIT), 0
            )
            - func.coalesce(
                func.sum(LedgerEntry.amount).filter(LedgerEntry.entry_type == ENTRY_DEBIT), 0
            )
        ).where(LedgerEntry.ledger_account_id == ledger_account_id)
    )
    ledger = int(result.scalar() or 0)
    account = await session.get(LedgerAccount, ledger_account_id)
    currency = account.currency if account else "NGN"
    return AccountBalance(
        ledger_account_id=ledger_account_id, currency=currency, ledger_balance=ledger, held=held
    )


async def held_balance(session: AsyncSession, wallet_id: UUID) -> int:
    """Total amount currently held against a wallet (active holds, minor units)."""
    result = await session.execute(
        select(func.coalesce(func.sum(Hold.amount), 0)).where(
            Hold.wallet_id == wallet_id, Hold.status.in_(ENCUMBRING_HOLD_STATUSES)
        )
    )
    return int(result.scalar() or 0)


async def wallet_balance(session: AsyncSession, wallet_id: UUID) -> WalletBalance:
    """Full derived balance for a wallet: ledger - active holds."""
    wallet = await session.get(Wallet, wallet_id)
    if wallet is None:
        raise WalletNotFound()
    result = await session.execute(
        select(LedgerAccount).where(LedgerAccount.wallet_id == wallet_id)
    )
    accounts = result.scalars().all()
    ledger = 0
    for account in accounts:
        cached = await account_balance(session, account.id)
        ledger += cached.ledger_balance
    held = await held_balance(session, wallet_id)
    return WalletBalance(
        wallet_id=wallet_id, currency=wallet.currency, ledger_balance=ledger, held=held
    )
