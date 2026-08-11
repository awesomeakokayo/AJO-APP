"""Public wallet API.

Read-mostly surface for wallet owners plus wallet creation. Financial
commands (credit, debit, transfer, holds, settlements, adjustments,
reversals) intentionally have no public HTTP endpoints: they are invoked
through controlled domain services by internal flows (contributions,
payouts) and authorized administrative tooling. This keeps the attack
surface minimal and puts every state change through the ledger engine.
"""

import uuid

from fastapi import APIRouter, Depends, Query
from pydantic import BaseModel, Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.dependencies import require_active_user
from app.auth.models import User
from app.db.base import get_session
from app.wallet import repository
from app.wallet.balances import wallet_balance
from app.wallet.exceptions import TransactionNotFound
from app.wallet.models import LedgerAccount, LedgerEntry, Transaction
from app.wallet.money import format_amount_kobo
from app.wallet.service import create_wallet

router = APIRouter(prefix="/wallets", tags=["wallets"])

DEFAULT_CURRENCY = "NGN"


class WalletCreateRequest(BaseModel):
    currency: str = Field(default=DEFAULT_CURRENCY, min_length=3, max_length=3)


def _money(kobo: int) -> str:
    """Major-unit decimal string for API output (minor units never leak)."""
    return str(format_amount_kobo(kobo))


def _wallet_out(wallet, balance=None) -> dict:
    return {
        "id": str(wallet.id),
        "status": wallet.status,
        "currency": wallet.currency,
        "created_at": wallet.created_at.isoformat(),
        "balance": (
            {
                "ledger": _money(balance.ledger_balance),
                "held": _money(balance.held),
                "available": _money(balance.available),
            }
            if balance is not None
            else None
        ),
    }


@router.post("", status_code=201)
async def create_wallet_endpoint(
    body: WalletCreateRequest,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(require_active_user),
):
    """Create the user's wallet (idempotent; 200-style payload if it exists)."""
    wallet, created = await create_wallet(session, user.id, currency=body.currency.upper())
    if created:
        await session.commit()
    return {"created": created, "wallet": _wallet_out(wallet)}


@router.get("")
async def list_my_wallets(
    session: AsyncSession = Depends(get_session),
    user: User = Depends(require_active_user),
):
    wallets = await repository.get_wallets_for_user(session, user.id)
    payload = []
    for wallet in wallets:
        payload.append(_wallet_out(wallet, await wallet_balance(session, wallet.id)))
    return {"wallets": payload}


@router.get("/me")
async def get_my_wallet(
    session: AsyncSession = Depends(get_session),
    user: User = Depends(require_active_user),
):
    wallet = await repository.get_default_wallet(session, user.id, DEFAULT_CURRENCY)
    if wallet is None:
        return {
            "wallet": {
                "id": None,
                "status": None,
                "currency": DEFAULT_CURRENCY,
                "created_at": None,
                "balance": None,
            }
        }
    return {"wallet": _wallet_out(wallet, await wallet_balance(session, wallet.id))}


@router.get("/me/balance")
async def get_my_balance(
    session: AsyncSession = Depends(get_session),
    user: User = Depends(require_active_user),
):
    wallet = await repository.get_default_wallet(session, user.id, DEFAULT_CURRENCY)
    if wallet is None:
        from app.wallet.exceptions import WalletNotFound

        raise WalletNotFound()
    balance = await wallet_balance(session, wallet.id)
    return {
        "wallet_id": str(wallet.id),
        "currency": wallet.currency,
        "ledger_balance": _money(balance.ledger_balance),
        "held": _money(balance.held),
        "available": _money(balance.available),
    }


@router.get("/me/transactions")
async def get_my_transactions(
    status: str | None = Query(default=None),
    transaction_type: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    session: AsyncSession = Depends(get_session),
    user: User = Depends(require_active_user),
):
    wallet = await repository.get_default_wallet(session, user.id, DEFAULT_CURRENCY)
    if wallet is None:
        return {"transactions": []}
    transactions = await repository.list_wallet_transactions(
        session,
        wallet.id,
        status=status,
        transaction_type=transaction_type,
        limit=limit,
        offset=offset,
    )
    return {
        "transactions": [
            {
                "id": str(txn.id),
                "type": txn.transaction_type,
                "status": txn.status,
                "currency": txn.currency,
                "description": txn.description,
                "correlation_id": txn.correlation_id,
                "created_at": txn.created_at.isoformat(),
                "posted_at": txn.posted_at.isoformat() if txn.posted_at else None,
                "reversed_at": txn.reversed_at.isoformat() if txn.reversed_at else None,
            }
            for txn in transactions
        ]
    }


async def _require_owned_transaction(
    session: AsyncSession, user: User, transaction_id: uuid.UUID
) -> Transaction:
    wallet = await repository.get_default_wallet(session, user.id, DEFAULT_CURRENCY)
    from app.wallet.exceptions import WalletNotFound

    if wallet is None:
        raise WalletNotFound()

    txn = await repository.get_transaction(session, transaction_id)
    if txn is None:
        raise TransactionNotFound()

    result = await session.execute(
        select(LedgerEntry)
        .join(LedgerAccount, LedgerAccount.id == LedgerEntry.ledger_account_id)
        .where(
            LedgerEntry.transaction_id == txn.id,
            LedgerAccount.wallet_id == wallet.id,
        )
    )
    if result.scalar_one_or_none() is None:
        raise TransactionNotFound(detail="Transaction not found for this wallet")
    return txn


@router.get("/me/transactions/{transaction_id}")
async def get_my_transaction_detail(
    transaction_id: uuid.UUID,
    session: AsyncSession = Depends(get_session),
    user: User = Depends(require_active_user),
):
    txn = await _require_owned_transaction(session, user, transaction_id)
    result = await session.execute(select(LedgerEntry).where(LedgerEntry.transaction_id == txn.id))
    legs = [
        {
            "id": str(leg.id),
            "entry_type": leg.entry_type,
            "amount": _money(leg.amount),
            "effective_at": leg.effective_at.isoformat(),
        }
        for leg in result.scalars().all()
    ]
    return {
        "id": str(txn.id),
        "type": txn.transaction_type,
        "status": txn.status,
        "currency": txn.currency,
        "description": txn.description,
        "correlation_id": txn.correlation_id,
        "created_at": txn.created_at.isoformat(),
        "posted_at": txn.posted_at.isoformat() if txn.posted_at else None,
        "reversed_at": txn.reversed_at.isoformat() if txn.reversed_at else None,
        "entries": legs,
    }


@router.get("/me/holds")
async def get_my_holds(
    status: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
    session: AsyncSession = Depends(get_session),
    user: User = Depends(require_active_user),
):
    wallet = await repository.get_default_wallet(session, user.id, DEFAULT_CURRENCY)
    if wallet is None:
        return {"holds": []}
    holds = await repository.list_wallet_holds(session, wallet.id, status=status, limit=limit)
    return {
        "holds": [
            {
                "id": str(hold.id),
                "amount": _money(hold.amount),
                "status": hold.status,
                "reason": hold.reason,
                "expires_at": hold.expires_at.isoformat() if hold.expires_at else None,
                "created_at": hold.created_at.isoformat(),
            }
            for hold in holds
        ]
    }
