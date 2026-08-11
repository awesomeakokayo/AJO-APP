"""Wallet & ledger persistence models.

Seven tables implement the Phase-3 wallet bounded context:

    * wallets             – one per (user, currency); balance is NEVER stored
    * ledger_accounts     – chart of accounts; platform accounts have NULL wallet_id
    * transactions        – single intent of record (double-entry header)
    * ledger_entries      – immutable debit/credit legs; balanced per transaction
    * holds               – encumbrances on available balance
    * settlements         – payout/withdrawal intent records (internal rail only)
    * wallet_audits       – audit trail for every wallet/ledger mutation

Immutability guarantees: ledger_entries are append-only in the service layer
and cannot be deleted from the database (RESTRICT FKs). Balances are always
derived from ledger entry sums; no balance column exists anywhere.
"""

import uuid
from datetime import datetime, timezone

from sqlalchemy import (
    CheckConstraint,
    Column,
    DateTime,
    Enum,
    ForeignKey,
    Index,
    String,
    Text,
    text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import BIGINT, JSONB, UUID

from app.db.base import Base


def _uuid() -> uuid.UUID:
    return uuid.uuid4()


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Wallet(Base):
    __tablename__ = "wallets"

    id = Column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    user_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    currency = Column(String(3), nullable=False)
    status = Column(
        Enum("active", "frozen", "suspended", "closed", name="wallet_status"),
        nullable=False,
        default="active",
    )
    metadata_ = Column(
        "metadata", JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )
    created_at = Column(DateTime(timezone=True), nullable=False, default=_utcnow)
    updated_at = Column(DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow)

    __table_args__ = (
        UniqueConstraint("user_id", "currency", name="uq_wallets_user_currency"),
        CheckConstraint("upper(currency) = currency", name="ck_wallets_currency_uppercase"),
    )

    def __repr__(self) -> str:  # pragma: no cover - debug helper
        return f"<Wallet {self.currency} status={self.status}>"


class LedgerAccount(Base):
    __tablename__ = "ledger_accounts"

    id = Column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    wallet_id = Column(
        UUID(as_uuid=True), ForeignKey("wallets.id", ondelete="CASCADE"), nullable=True, index=True
    )
    account_type = Column(
        Enum(
            "user_wallet",
            "ajo_platform",
            "circle_escrow",
            "pending_settlement",
            "fees",
            "suspense",
            "system_reserve",
            name="ledger_account_type",
        ),
        nullable=False,
    )
    currency = Column(String(3), nullable=False)
    status = Column(
        Enum("active", "closed", name="ledger_account_status"), nullable=False, default="active"
    )
    metadata_ = Column(
        "metadata", JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )
    created_at = Column(DateTime(timezone=True), nullable=False, default=_utcnow)
    updated_at = Column(DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow)

    # Platform accounts are singletons per (type, currency): enforce with a
    # partial unique index (wallet_id IS NULL) defined in __table_args__.
    __table_args__ = (
        CheckConstraint("upper(currency) = currency", name="ck_ledger_accounts_currency_uppercase"),
        Index(
            "uq_ledger_accounts_system_type_currency",
            "account_type",
            "currency",
            unique=True,
            postgresql_where=text("wallet_id IS NULL"),
        ),
    )

    def __repr__(self) -> str:  # pragma: no cover - debug helper
        return f"<LedgerAccount {self.account_type} {self.currency} status={self.status}>"


class Transaction(Base):
    __tablename__ = "transactions"

    id = Column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    transaction_type = Column(
        Enum(
            "wallet_credit",
            "wallet_debit",
            "internal_transfer",
            "hold_capture",
            "adjustment",
            "reversal",
            "settlement",
            name="transaction_type",
        ),
        nullable=False,
    )
    status = Column(
        Enum("pending", "posted", "failed", "reversed", "cancelled", name="transaction_status"),
        nullable=False,
        default="pending",
    )
    currency = Column(String(3), nullable=False)
    idempotency_key = Column(String(255), nullable=True)
    reference_type = Column(String(60), nullable=True)
    reference_id = Column(UUID(as_uuid=True), nullable=True)
    description = Column(String(255), nullable=True)
    created_by = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True
    )
    correlation_id = Column(String(100), nullable=True, index=True)
    metadata_ = Column(
        "metadata", JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )
    created_at = Column(DateTime(timezone=True), nullable=False, default=_utcnow)
    posted_at = Column(DateTime(timezone=True), nullable=True)
    reversed_at = Column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        CheckConstraint("upper(currency) = currency", name="ck_transactions_currency_uppercase"),
        Index(
            "uq_transactions_idempotency_key",
            "idempotency_key",
            unique=True,
            postgresql_where=text("idempotency_key IS NOT NULL"),
        ),
        Index("ix_transactions_reference", "reference_type", "reference_id"),
        Index("ix_transactions_status", "status"),
    )

    def __repr__(self) -> str:  # pragma: no cover - debug helper
        return f"<Transaction {self.transaction_type} status={self.status}>"


class LedgerEntry(Base):
    __tablename__ = "ledger_entries"

    id = Column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    transaction_id = Column(
        UUID(as_uuid=True),
        ForeignKey("transactions.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    ledger_account_id = Column(
        UUID(as_uuid=True),
        ForeignKey("ledger_accounts.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    entry_type = Column(
        Enum("debit", "credit", name="ledger_entry_type"), nullable=False, index=True
    )
    amount = Column(BIGINT, nullable=False)
    currency = Column(String(3), nullable=False)
    reference_type = Column(String(60), nullable=True)
    reference_id = Column(UUID(as_uuid=True), nullable=True)
    description = Column(String(255), nullable=True)
    effective_at = Column(DateTime(timezone=True), nullable=False, default=_utcnow)
    metadata_ = Column(
        "metadata", JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )
    created_at = Column(DateTime(timezone=True), nullable=False, default=_utcnow)

    __table_args__ = (
        CheckConstraint("amount > 0", name="ck_ledger_entries_amount_positive"),
        CheckConstraint("upper(currency) = currency", name="ck_ledger_entries_currency_uppercase"),
        Index("ix_ledger_entries_account_effective", "ledger_account_id", "effective_at"),
        Index("ix_ledger_entries_account_type", "ledger_account_id", "entry_type"),
        Index("ix_ledger_entries_reference", "reference_type", "reference_id"),
    )

    def __repr__(self) -> str:  # pragma: no cover - debug helper
        return f"<LedgerEntry {self.entry_type} {self.amount}>"


class Hold(Base):
    __tablename__ = "holds"

    id = Column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    wallet_id = Column(
        UUID(as_uuid=True),
        ForeignKey("wallets.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    ledger_account_id = Column(
        UUID(as_uuid=True),
        ForeignKey("ledger_accounts.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    transaction_id = Column(
        UUID(as_uuid=True), ForeignKey("transactions.id", ondelete="CASCADE"), nullable=True
    )
    amount = Column(BIGINT, nullable=False)
    currency = Column(String(3), nullable=False)
    status = Column(
        Enum("active", "captured", "released", "expired", "cancelled", name="hold_status"),
        nullable=False,
        default="active",
    )
    reason = Column(String(255), nullable=True)
    reference_type = Column(String(60), nullable=True)
    reference_id = Column(UUID(as_uuid=True), nullable=True)
    expires_at = Column(DateTime(timezone=True), nullable=True)
    metadata_ = Column(
        "metadata", JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )
    created_at = Column(DateTime(timezone=True), nullable=False, default=_utcnow)
    released_at = Column(DateTime(timezone=True), nullable=True)
    captured_at = Column(DateTime(timezone=True), nullable=True)
    expired_at = Column(DateTime(timezone=True), nullable=True)
    cancelled_at = Column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        CheckConstraint("amount > 0", name="ck_holds_amount_positive"),
        CheckConstraint("upper(currency) = currency", name="ck_holds_currency_uppercase"),
        Index("ix_holds_wallet_status", "wallet_id", "status"),
        Index("ix_holds_reference", "reference_type", "reference_id"),
    )

    def __repr__(self) -> str:  # pragma: no cover - debug helper
        return f"<Hold {self.amount} {self.currency} status={self.status}>"


class Settlement(Base):
    __tablename__ = "settlements"

    id = Column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    transaction_id = Column(
        UUID(as_uuid=True),
        ForeignKey("transactions.id", ondelete="CASCADE"),
        nullable=True,
        unique=True,
    )
    wallet_id = Column(
        UUID(as_uuid=True), ForeignKey("wallets.id", ondelete="SET NULL"), nullable=True, index=True
    )
    currency = Column(String(3), nullable=False)
    amount = Column(BIGINT, nullable=False)
    status = Column(
        Enum("pending", "settled", "failed", "reversed", name="settlement_status"),
        nullable=False,
        default="pending",
    )
    provider = Column(String(60), nullable=False, default="internal")
    reference_type = Column(String(60), nullable=True)
    reference_id = Column(UUID(as_uuid=True), nullable=True)
    metadata_ = Column(
        "metadata", JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )
    created_at = Column(DateTime(timezone=True), nullable=False, default=_utcnow)
    settled_at = Column(DateTime(timezone=True), nullable=True)
    failed_at = Column(DateTime(timezone=True), nullable=True)
    reversed_at = Column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        CheckConstraint("amount > 0", name="ck_settlements_amount_positive"),
        CheckConstraint("upper(currency) = currency", name="ck_settlements_currency_uppercase"),
        Index("ix_settlements_wallet_status", "wallet_id", "status"),
        Index("ix_settlements_reference", "reference_type", "reference_id"),
    )

    def __repr__(self) -> str:  # pragma: no cover - debug helper
        return f"<Settlement {self.amount} {self.currency} status={self.status}>"


class WalletAudit(Base):
    __tablename__ = "wallet_audits"

    id = Column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    wallet_id = Column(
        UUID(as_uuid=True), ForeignKey("wallets.id", ondelete="CASCADE"), nullable=True, index=True
    )
    transaction_id = Column(
        UUID(as_uuid=True), ForeignKey("transactions.id", ondelete="CASCADE"), nullable=True
    )
    actor_user_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True
    )
    action = Column(String(100), nullable=False, index=True)
    entity_type = Column(String(80), nullable=False)
    entity_id = Column(UUID(as_uuid=True), nullable=True)
    reason = Column(String(500), nullable=True)
    details = Column(Text, nullable=True)
    correlation_id = Column(String(100), nullable=True, index=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=_utcnow)

    __table_args__ = (Index("ix_wallet_audits_wallet_created", "wallet_id", "created_at"),)

    def __repr__(self) -> str:  # pragma: no cover - debug helper
        return f"<WalletAudit {self.action} wallet={self.wallet_id}>"
