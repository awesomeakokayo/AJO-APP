"""payments bounded context: intents, attempts, webhooks, refunds, reconciliation

Revision ID: 0005
Revises: 0004
Create Date: 2026-08-12 09:00:00.000000
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0005"
down_revision: Union[str, None] = "0004"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


_ENUM_VALUES: dict[str, tuple[str, ...]] = {
    "payment_intent_status": (
        "created",
        "pending",
        "processing",
        "succeeded",
        "failed",
        "expired",
        "cancelled",
        "unknown",
    ),
    "payment_attempt_status": (
        "created",
        "pending",
        "processing",
        "succeeded",
        "failed",
        "abandoned",
        "unknown",
    ),
    "payment_method_type": ("card", "bank_transfer"),
    "payment_method_status": ("active", "inactive"),
    "webhook_processing_status": ("pending", "processed", "failed", "skipped"),
    "refund_status": ("requested", "processing", "succeeded", "failed"),
    "payment_reconciliation_status": ("running", "completed", "failed"),
}


def _create_enum_types() -> None:
    bind = op.get_bind()
    for name, values in _ENUM_VALUES.items():
        postgresql.ENUM(*values, name=name).create(bind, checkfirst=True)


def upgrade() -> None:
    _create_enum_types()
    op.create_table(
        "payment_intents",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "wallet_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("wallets.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("amount_minor", postgresql.BIGINT(), nullable=False),
        sa.Column("currency", sa.String(3), nullable=False),
        sa.Column("purpose", sa.String(60), nullable=False),
        sa.Column("reference", sa.String(100), nullable=True),
        sa.Column(
            "status",
            postgresql.ENUM(
                "created",
                "pending",
                "processing",
                "succeeded",
                "failed",
                "expired",
                "cancelled",
                "unknown",
                name="payment_intent_status",
                create_type=False,
            ),
            nullable=False,
        ),
        sa.Column("idempotency_key", sa.String(255), nullable=True),
        sa.Column("provider", sa.String(60), nullable=True),
        sa.Column(
            "metadata",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("succeeded_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("failed_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("amount_minor > 0", name="ck_payment_intents_amount_positive"),
        sa.CheckConstraint(
            "upper(currency) = currency", name="ck_payment_intents_currency_uppercase"
        ),
        sa.CheckConstraint(
            "status IN ('created','pending','processing','succeeded','failed',"
            "'expired','cancelled','unknown')",
            name="ck_payment_intents_status",
        ),
        sa.CheckConstraint(
            "purpose IN ('wallet_funding','circle_contribution','payout','other')",
            name="ck_payment_intents_purpose",
        ),
    )
    op.create_index("ix_payment_intents_user_id", "payment_intents", ["user_id"])
    op.create_index("ix_payment_intents_wallet_id", "payment_intents", ["wallet_id"])
    op.create_index(
        "uq_payment_intents_idempotency_key",
        "payment_intents",
        ["idempotency_key"],
        unique=True,
        postgresql_where=sa.text("idempotency_key IS NOT NULL"),
    )
    op.create_index("ix_payment_intents_user_status", "payment_intents", ["user_id", "status"])
    op.create_index("ix_payment_intents_reference", "payment_intents", ["reference"])

    op.create_table(
        "payment_attempts",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "payment_intent_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("payment_intents.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("provider", sa.String(60), nullable=False),
        sa.Column("provider_reference", sa.String(200), nullable=True),
        sa.Column(
            "method_type",
            postgresql.ENUM("card", "bank_transfer", name="payment_method_type", create_type=False),
            nullable=False,
        ),
        sa.Column(
            "status",
            postgresql.ENUM(
                "created",
                "pending",
                "processing",
                "succeeded",
                "failed",
                "abandoned",
                "unknown",
                name="payment_attempt_status",
                create_type=False,
            ),
            nullable=False,
        ),
        sa.Column("amount_minor", postgresql.BIGINT(), nullable=False),
        sa.Column("currency", sa.String(3), nullable=False),
        sa.Column("idempotency_key", sa.String(255), nullable=True),
        sa.Column("error_code", sa.String(100), nullable=True),
        sa.Column("error_message", sa.Text(), nullable=True),
        sa.Column(
            "request_metadata",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column(
            "response_metadata",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("amount_minor > 0", name="ck_payment_attempts_amount_positive"),
        sa.CheckConstraint(
            "upper(currency) = currency", name="ck_payment_attempts_currency_uppercase"
        ),
        sa.CheckConstraint(
            "status IN ('created','pending','processing','succeeded','failed',"
            "'abandoned','unknown')",
            name="ck_payment_attempts_status",
        ),
    )
    op.create_index(
        "ix_payment_attempts_payment_intent_id", "payment_attempts", ["payment_intent_id"]
    )
    op.create_index(
        "uq_payment_attempts_provider_reference",
        "payment_attempts",
        ["provider", "provider_reference"],
        unique=True,
        postgresql_where=sa.text("provider_reference IS NOT NULL"),
    )
    op.create_index(
        "ix_payment_attempts_intent_created",
        "payment_attempts",
        ["payment_intent_id", "created_at"],
    )

    op.create_table(
        "payment_methods",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "method_type",
            postgresql.ENUM("card", "bank_transfer", name="payment_method_type", create_type=False),
            nullable=False,
        ),
        sa.Column("provider", sa.String(60), nullable=False),
        sa.Column("provider_reference", sa.String(200), nullable=True),
        sa.Column("display", sa.String(80), nullable=True),
        sa.Column(
            "status",
            postgresql.ENUM("active", "inactive", name="payment_method_status", create_type=False),
            nullable=False,
        ),
        sa.Column("account_number", sa.String(20), nullable=True),
        sa.Column("bank_code", sa.String(20), nullable=True),
        sa.Column("account_name", sa.String(120), nullable=True),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "metadata",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("status IN ('active','inactive')", name="ck_payment_methods_status"),
    )
    op.create_index("ix_payment_methods_user_id", "payment_methods", ["user_id"])
    op.create_index("ix_payment_methods_method_type", "payment_methods", ["method_type"])
    op.create_index("ix_payment_methods_user_type", "payment_methods", ["user_id", "method_type"])

    op.create_table(
        "provider_transactions",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "payment_attempt_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("payment_attempts.id", ondelete="RESTRICT"),
            nullable=True,
        ),
        sa.Column("provider", sa.String(60), nullable=False),
        sa.Column("provider_reference", sa.String(200), nullable=False),
        sa.Column("status", sa.String(60), nullable=False),
        sa.Column("amount_minor", postgresql.BIGINT(), nullable=False),
        sa.Column("currency", sa.String(3), nullable=False),
        sa.Column("paid_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "metadata",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("amount_minor > 0", name="ck_provider_transactions_amount_positive"),
        sa.CheckConstraint(
            "upper(currency) = currency", name="ck_provider_transactions_currency_uppercase"
        ),
    )
    op.create_index(
        "ix_provider_transactions_payment_attempt_id",
        "provider_transactions",
        ["payment_attempt_id"],
    )
    op.create_index(
        "uq_provider_transactions_provider_ref",
        "provider_transactions",
        ["provider", "provider_reference"],
        unique=True,
    )
    op.create_index(
        "ix_provider_transactions_provider_paid", "provider_transactions", ["provider", "paid_at"]
    )

    op.create_table(
        "webhook_events",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("provider", sa.String(60), nullable=False),
        sa.Column("provider_event_id", sa.String(200), nullable=True),
        sa.Column("event_type", sa.String(120), nullable=True),
        sa.Column("signature_verified", sa.Boolean(), nullable=False),
        sa.Column(
            "processing_status",
            postgresql.ENUM(
                "pending",
                "processed",
                "failed",
                "skipped",
                name="webhook_processing_status",
                create_type=False,
            ),
            nullable=False,
        ),
        sa.Column("received_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("processed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("attempt_count", sa.Integer(), nullable=False),
        sa.Column("payment_reference", sa.String(200), nullable=True),
        sa.Column("payload_hash", sa.String(64), nullable=False),
        sa.Column("error_code", sa.String(100), nullable=True),
        sa.Column(
            "metadata",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.CheckConstraint(
            "signature_verified IN (true, false)",
            name="ck_webhook_events_signature_verified",
        ),
    )
    op.create_index("ix_webhook_events_provider", "webhook_events", ["provider"])
    op.create_index(
        "uq_webhook_events_provider_event",
        "webhook_events",
        ["provider", "provider_event_id"],
        unique=True,
        postgresql_where=sa.text("provider_event_id IS NOT NULL"),
    )
    op.create_index("ix_webhook_events_status", "webhook_events", ["processing_status"])
    op.create_index("ix_webhook_events_payment_reference", "webhook_events", ["payment_reference"])

    op.create_table(
        "refunds",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "payment_intent_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("payment_intents.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "payment_attempt_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("payment_attempts.id", ondelete="RESTRICT"),
            nullable=True,
        ),
        sa.Column("provider", sa.String(60), nullable=False),
        sa.Column("provider_reference", sa.String(200), nullable=True),
        sa.Column("amount_minor", postgresql.BIGINT(), nullable=False),
        sa.Column("currency", sa.String(3), nullable=False),
        sa.Column(
            "status",
            postgresql.ENUM(
                "requested",
                "processing",
                "succeeded",
                "failed",
                name="refund_status",
                create_type=False,
            ),
            nullable=False,
        ),
        sa.Column("reason", sa.String(500), nullable=True),
        sa.Column("ledger_transaction_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("idempotency_key", sa.String(255), nullable=True),
        sa.Column(
            "metadata",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("amount_minor > 0", name="ck_refunds_amount_positive"),
        sa.CheckConstraint("upper(currency) = currency", name="ck_refunds_currency_uppercase"),
        sa.CheckConstraint(
            "status IN ('requested','processing','succeeded','failed')",
            name="ck_refunds_status",
        ),
    )
    op.create_index("ix_refunds_payment_intent_id", "refunds", ["payment_intent_id"])
    op.create_index("ix_refunds_payment_attempt_id", "refunds", ["payment_attempt_id"])
    op.create_index(
        "uq_refunds_idempotency_key",
        "refunds",
        ["idempotency_key"],
        unique=True,
        postgresql_where=sa.text("idempotency_key IS NOT NULL"),
    )
    op.create_index(
        "uq_refunds_provider_reference",
        "refunds",
        ["provider", "provider_reference"],
        unique=True,
        postgresql_where=sa.text("provider_reference IS NOT NULL"),
    )
    op.create_index("ix_refunds_intent_status", "refunds", ["payment_intent_id", "status"])

    op.create_table(
        "payment_reconciliations",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("provider", sa.String(60), nullable=True),
        sa.Column("scope", sa.String(60), nullable=False),
        sa.Column(
            "status",
            postgresql.ENUM(
                "running",
                "completed",
                "failed",
                name="payment_reconciliation_status",
                create_type=False,
            ),
            nullable=False,
        ),
        sa.Column(
            "findings",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'[]'::jsonb"),
        ),
        sa.Column(
            "summary",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=True,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("finished_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.create_index("ix_payment_reconciliations_provider", "payment_reconciliations", ["provider"])

    op.create_table(
        "payment_audits",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("payment_intent_id", postgresql.UUID(as_uuid=True), nullable=True),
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
    op.create_index("ix_payment_audits_user_id", "payment_audits", ["user_id"])
    op.create_index("ix_payment_audits_payment_intent_id", "payment_audits", ["payment_intent_id"])
    op.create_index("ix_payment_audits_actor_user_id", "payment_audits", ["actor_user_id"])
    op.create_index("ix_payment_audits_action", "payment_audits", ["action"])
    op.create_index("ix_payment_audits_correlation_id", "payment_audits", ["correlation_id"])
    op.create_index(
        "ix_payment_audits_intent_created", "payment_audits", ["payment_intent_id", "created_at"]
    )


def downgrade() -> None:
    for table in (
        "payment_audits",
        "payment_reconciliations",
        "refunds",
        "webhook_events",
        "provider_transactions",
        "payment_methods",
        "payment_attempts",
        "payment_intents",
    ):
        op.drop_table(table)

    for name in _ENUM_VALUES:
        sa.Enum(name=name).drop(op.get_bind(), checkfirst=True)
