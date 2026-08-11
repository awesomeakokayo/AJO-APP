"""Data access for the wallet bounded context.

Reads/writes go through these helpers so the service layer stays
persistence-agnostic and transaction boundaries are clear. Mutating helpers
only stage rows on the session; the caller commits through the request-scoped
get_session dependency. Row locks (FOR UPDATE) are explicit here — every
money-moving command locks the affected ledger accounts first.
"""

from datetime import datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.wallet.constants import WALLET_STATUS_ACTIVE
from app.wallet.models import (
    Hold,
    LedgerAccount,
    Settlement,
    Transaction,
    Wallet,
    WalletAudit,
)


# --------------------------------------------------------------------- wallets


async def get_wallet(session: AsyncSession, wallet_id: UUID) -> Wallet | None:
    result = await session.execute(select(Wallet).where(Wallet.id == wallet_id))
    return result.scalar_one_or_none()


async def get_wallets_for_user(
    session: AsyncSession, user_id: UUID, *, currency: str | None = None
) -> list[Wallet]:
    stmt = select(Wallet).where(Wallet.user_id == user_id)
    if currency is not None:
        stmt = stmt.where(Wallet.currency == currency)
    result = await session.execute(stmt.order_by(Wallet.created_at))
    return list(result.scalars().all())


async def get_default_wallet(
    session: AsyncSession, user_id: UUID, currency: str = "NGN"
) -> Wallet | None:
    result = await session.execute(
        select(Wallet).where(Wallet.user_id == user_id, Wallet.currency == currency)
    )
    return result.scalar_one_or_none()


# ------------------------------------------------------------ ledger accounts


async def get_account(session: AsyncSession, account_id: UUID) -> LedgerAccount | None:
    result = await session.execute(select(LedgerAccount).where(LedgerAccount.id == account_id))
    return result.scalar_one_or_none()


async def lock_account(session: AsyncSession, account_id: UUID) -> LedgerAccount | None:
    """SELECT ... FOR UPDATE: the serialization point for money movement."""
    result = await session.execute(
        select(LedgerAccount).where(LedgerAccount.id == account_id).with_for_update()
    )
    return result.scalar_one_or_none()


async def get_user_account(session: AsyncSession, wallet_id: UUID) -> LedgerAccount | None:
    """The wallet's personal user_wallet ledger account."""
    result = await session.execute(
        select(LedgerAccount).where(
            LedgerAccount.wallet_id == wallet_id, LedgerAccount.account_type == "user_wallet"
        )
    )
    return result.scalar_one_or_none()


async def get_system_account(
    session: AsyncSession, account_type: str, currency: str = "NGN"
) -> LedgerAccount | None:
    result = await session.execute(
        select(LedgerAccount).where(
            LedgerAccount.account_type == account_type,
            LedgerAccount.currency == currency,
            LedgerAccount.wallet_id.is_(None),
        )
    )
    return result.scalar_one_or_none()


async def get_or_create_system_account(
    session: AsyncSession, account_type: str, currency: str = "NGN"
) -> LedgerAccount:
    """Idempotently obtain a platform-scoped singleton account (partial unique)."""
    existing = await get_system_account(session, account_type, currency)
    if existing is not None:
        return existing
    account = LedgerAccount(
        wallet_id=None, account_type=account_type, currency=currency, status="active"
    )
    session.add(account)
    await session.flush()
    return account


# ---------------------------------------------------------------- transactions


async def get_transaction(session: AsyncSession, transaction_id: UUID) -> Transaction | None:
    result = await session.execute(select(Transaction).where(Transaction.id == transaction_id))
    return result.scalar_one_or_none()


async def list_wallet_transactions(
    session: AsyncSession,
    wallet_id: UUID,
    *,
    status: str | None = None,
    transaction_type: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> list[Transaction]:
    """Transactions that posted entries on any of the wallet's accounts."""
    accounts = (
        (await session.execute(select(LedgerAccount).where(LedgerAccount.wallet_id == wallet_id)))
        .scalars()
        .all()
    )
    if not accounts:
        return []
    from app.wallet.models import LedgerEntry

    stmt = (
        select(Transaction)
        .join(LedgerEntry, LedgerEntry.transaction_id == Transaction.id)
        .where(LedgerEntry.ledger_account_id.in_([acc.id for acc in accounts]))
        .distinct()
        .order_by(Transaction.created_at.desc())
        .limit(limit)
        .offset(offset)
    )
    if status is not None:
        stmt = stmt.where(Transaction.status == status)
    if transaction_type is not None:
        stmt = stmt.where(Transaction.transaction_type == transaction_type)
    result = await session.execute(stmt)
    return list(result.scalars().all())


# ---------------------------------------------------------------------- holds


async def get_hold(session: AsyncSession, hold_id: UUID) -> Hold | None:
    result = await session.execute(select(Hold).where(Hold.id == hold_id))
    return result.scalar_one_or_none()


async def get_hold_by_reference(
    session: AsyncSession, reference_type: str, reference_id: UUID
) -> Hold | None:
    result = await session.execute(
        select(Hold).where(Hold.reference_type == reference_type, Hold.reference_id == reference_id)
    )
    return result.scalar_one_or_none()


async def list_wallet_holds(
    session: AsyncSession, wallet_id: UUID, *, status: str | None = None, limit: int = 50
) -> list[Hold]:
    stmt = (
        select(Hold)
        .where(Hold.wallet_id == wallet_id)
        .order_by(Hold.created_at.desc())
        .limit(limit)
    )
    if status is not None:
        stmt = stmt.where(Hold.status == status)
    result = await session.execute(stmt)
    return list(result.scalars().all())


async def list_expired_holds(session: AsyncSession, now: datetime) -> list[Hold]:
    result = await session.execute(
        select(Hold).where(
            Hold.status == "active",
            Hold.expires_at.is_not(None),
            Hold.expires_at < now,
        )
    )
    return list(result.scalars().all())


# --------------------------------------------------------------- settlements


async def get_settlement(session: AsyncSession, settlement_id: UUID) -> Settlement | None:
    result = await session.execute(select(Settlement).where(Settlement.id == settlement_id))
    return result.scalar_one_or_none()


async def get_settlement_by_reference(
    session: AsyncSession, reference_type: str, reference_id: UUID
) -> Settlement | None:
    result = await session.execute(
        select(Settlement).where(
            Settlement.reference_type == reference_type, Settlement.reference_id == reference_id
        )
    )
    return result.scalar_one_or_none()


async def list_wallet_settlements(
    session: AsyncSession, wallet_id: UUID, *, status: str | None = None, limit: int = 50
) -> list[Settlement]:
    stmt = (
        select(Settlement)
        .where(Settlement.wallet_id == wallet_id)
        .order_by(Settlement.created_at.desc())
        .limit(limit)
    )
    if status is not None:
        stmt = stmt.where(Settlement.status == status)
    result = await session.execute(stmt)
    return list(result.scalars().all())


# --------------------------------------------------------------------- audits


async def record_wallet_audit(
    session: AsyncSession,
    *,
    wallet_id: UUID | None,
    transaction_id: UUID | None,
    actor_user_id: UUID | None,
    action: str,
    entity_type: str,
    entity_id: UUID | None = None,
    reason: str | None = None,
    details: str | None = None,
    correlation_id: str | None = None,
) -> WalletAudit:
    audit = WalletAudit(
        wallet_id=wallet_id,
        transaction_id=transaction_id,
        actor_user_id=actor_user_id,
        action=action,
        entity_type=entity_type,
        entity_id=entity_id,
        reason=reason,
        details=details,
        correlation_id=correlation_id,
    )
    session.add(audit)
    await session.flush()
    return audit


# ------------------------------------------------------------ active/resolve


async def require_active_wallet(session: AsyncSession, wallet_id: UUID) -> Wallet:
    """Fetch a wallet and enforce it can move money."""
    from app.wallet.exceptions import WalletNotActive, WalletNotFound

    wallet = await get_wallet(session, wallet_id)
    if wallet is None:
        raise WalletNotFound()
    if wallet.status != WALLET_STATUS_ACTIVE:
        raise WalletNotActive(detail=f"Wallet is {wallet.status}")
    return wallet
