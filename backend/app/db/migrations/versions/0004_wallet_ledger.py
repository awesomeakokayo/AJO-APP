"""wallet & ledger: double-entry financial core

Revision ID: 0004
Revises: 0003
Create Date: 2026-08-11 09:00:00.000000
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0004"
down_revision: Union[str, None] = "0003"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _enums() -> list[str]:
    return [
        "wallet_status",
        "ledger_account_type",
        "ledger_account_status",
        "ledger_entry_type",
        "transaction_type",
        "transaction_status",
        "hold_status",
        "settlement_status",
    ]


def upgrade() -> None:
    op.create_table(
        "wallets",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("currency", sa.String(3), nullable=False),
        sa.Column(
            "status",
            sa.Enum("active", "frozen", "suspended", "closed", name="wallet_status"),
            nullable=False,
        ),
        sa.Column(
            "metadata",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("user_id", "currency", name="uq_wallets_user_currency"),
        sa.CheckConstraint("upper(currency) = currency", name="ck_wallets_currency_uppercase"),
    )
    op.create_index("ix_wallets_user_id", "wallets", ["user_id"])
    op.create_index("ix_wallets_status", "wallets", ["status"])

    op.create_table(
        "ledger_accounts",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "wallet_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("wallets.id", ondelete="CASCADE"),
            nullable=True,
        ),
        sa.Column(
            "account_type",
            sa.Enum(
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
        ),
        sa.Column("currency", sa.String(3), nullable=False),
        sa.Column(
            "status",
            sa.Enum("active", "closed", name="ledger_account_status"),
            nullable=False,
        ),
        sa.Column(
            "metadata",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "upper(currency) = currency", name="ck_ledger_accounts_currency_uppercase"
        ),
    )
    op.create_index("ix_ledger_accounts_wallet_id", "ledger_accounts", ["wallet_id"])
    op.create_index(
        "uq_ledger_accounts_system_type_currency",
        "ledger_accounts",
        ["account_type", "currency"],
        unique=True,
        postgresql_where=sa.text("wallet_id IS NULL"),
    )

    op.create_table(
        "transactions",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "transaction_type",
            sa.Enum(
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
        ),
        sa.Column(
            "status",
            sa.Enum(
                "pending", "posted", "failed", "reversed", "cancelled", name="transaction_status"
            ),
            nullable=False,
        ),
        sa.Column("currency", sa.String(3), nullable=False),
        sa.Column("idempotency_key", sa.String(255), nullable=True),
        sa.Column("reference_type", sa.String(60), nullable=True),
        sa.Column("reference_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("description", sa.String(255), nullable=True),
        sa.Column(
            "created_by",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("correlation_id", sa.String(100), nullable=True),
        sa.Column(
            "metadata",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("posted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("reversed_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "upper(currency) = currency", name="ck_transactions_currency_uppercase"
        ),
    )
    op.create_index(
        "uq_transactions_idempotency_key",
        "transactions",
        ["idempotency_key"],
        unique=True,
        postgresql_where=sa.text("idempotency_key IS NOT NULL"),
    )
    op.create_index("ix_transactions_created_by", "transactions", ["created_by"])
    op.create_index("ix_transactions_correlation_id", "transactions", ["correlation_id"])
    op.create_index("ix_transactions_reference", "transactions", ["reference_type", "reference_id"])
    op.create_index("ix_transactions_status", "transactions", ["status"])

    op.create_table(
        "ledger_entries",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "transaction_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("transactions.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "ledger_account_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("ledger_accounts.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "entry_type",
            sa.Enum("debit", "credit", name="ledger_entry_type"),
            nullable=False,
        ),
        sa.Column("amount", postgresql.BIGINT(), nullable=False),
        sa.Column("currency", sa.String(3), nullable=False),
        sa.Column("reference_type", sa.String(60), nullable=True),
        sa.Column("reference_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("description", sa.String(255), nullable=True),
        sa.Column("effective_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "metadata",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("amount > 0", name="ck_ledger_entries_amount_positive"),
        sa.CheckConstraint(
            "upper(currency) = currency", name="ck_ledger_entries_currency_uppercase"
        ),
    )
    op.create_index("ix_ledger_entries_transaction_id", "ledger_entries", ["transaction_id"])
    op.create_index("ix_ledger_entries_ledger_account_id", "ledger_entries", ["ledger_account_id"])
    op.create_index("ix_ledger_entries_entry_type", "ledger_entries", ["entry_type"])
    op.create_index(
        "ix_ledger_entries_account_effective", "ledger_entries", ["ledger_account_id", "effective_at"]
    )
    op.create_index(
        "ix_ledger_entries_account_type", "ledger_entries", ["ledger_account_id", "entry_type"]
    )
    op.create_index("ix_ledger_entries_reference", "ledger_entries", ["reference_type", "reference_id"])

    op.create_table(
        "holds",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "wallet_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("wallets.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "ledger_account_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("ledger_accounts.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "transaction_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("transactions.id", ondelete="CASCADE"),
            nullable=True,
        ),
        sa.Column("amount", postgresql.BIGINT(), nullable=False),
        sa.Column("currency", sa.String(3), nullable=False),
        sa.Column(
            "status",
            sa.Enum("active", "captured", "released", "expired", "cancelled", name="hold_status"),
            nullable=False,
        ),
        sa.Column("reason", sa.String(255), nullable=True),
        sa.Column("reference_type", sa.String(60), nullable=True),
        sa.Column("reference_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "metadata",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("released_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("captured_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("expired_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("cancelled_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("amount > 0", name="ck_holds_amount_positive"),
        sa.CheckConstraint("upper(currency) = currency", name="ck_holds_currency_uppercase"),
    )
    op.create_index("ix_holds_wallet_id", "holds", ["wallet_id"])
    op.create_index("ix_holds_ledger_account_id", "holds", ["ledger_account_id"])
    op.create_index("ix_holds_wallet_status", "holds", ["wallet_id", "status"])
    op.create_index("ix_holds_reference", "holds", ["reference_type", "reference_id"])

    op.create_table(
        "settlements",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "transaction_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("transactions.id", ondelete="CASCADE"),
            nullable=True,
            unique=True,
        ),
        sa.Column(
            "wallet_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("wallets.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("currency", sa.String(3), nullable=False),
        sa.Column("amount", postgresql.BIGINT(), nullable=False),
        sa.Column(
            "status",
            sa.Enum("pending", "settled", "failed", "reversed", name="settlement_status"),
            nullable=False,
        ),
        sa.Column("provider", sa.String(60), nullable=False),
        sa.Column("reference_type", sa.String(60), nullable=True),
        sa.Column("reference_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column(
            "metadata",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("settled_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("failed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("reversed_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("amount > 0", name="ck_settlements_amount_positive"),
        sa.CheckConstraint(
            "upper(currency) = currency", name="ck_settlements_currency_uppercase"
        ),
    )
    op.create_index("ix_settlements_wallet_id", "settlements", ["wallet_id"])
    op.create_index("ix_settlements_wallet_status", "settlements", ["wallet_id", "status"])
    op.create_index("ix_settlements_reference", "settlements", ["reference_type", "reference_id"])

    op.create_table(
        "wallet_audits",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "wallet_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("wallets.id", ondelete="CASCADE"),
            nullable=True,
        ),
        sa.Column(
            "transaction_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("transactions.id", ondelete="CASCADE"),
            nullable=True,
        ),
        sa.Column(
            "actor_user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("action", sa.String(100), nullable=False),
        sa.Column("entity_type", sa.String(80), nullable=False),
        sa.Column("entity_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("reason", sa.String(500), nullable=True),
        sa.Column("details", sa.Text(), nullable=True),
        sa.Column("correlation_id", sa.String(100), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_wallet_audits_wallet_id", "wallet_audits", ["wallet_id"])
    op.create_index("ix_wallet_audits_actor_user_id", "wallet_audits", ["actor_user_id"])
    op.create_index("ix_wallet_audits_action", "wallet_audits", ["action"])
    op.create_index("ix_wallet_audits_correlation_id", "wallet_audits", ["correlation_id"])
    op.create_index("ix_wallet_audits_wallet_created", "wallet_audits", ["wallet_id", "created_at"])


def downgrade() -> None:
    for table in (
        "wallet_audits",
        "settlements",
        "holds",
        "ledger_entries",
        "transactions",
        "ledger_accounts",
        "wallets",
    ):
        op.drop_table(table)

    for name in _enums():
        sa.Enum(name=name).drop(op.get_bind(), checkfirst=True)