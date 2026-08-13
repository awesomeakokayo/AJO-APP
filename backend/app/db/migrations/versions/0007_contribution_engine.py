"""Add Phase 5 contribution engine tables.

Revision ID: 0007
Revises: 0006
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0007"
down_revision = "0006"
branch_labels = None
depends_on = None


def _uuid():
    return postgresql.UUID(as_uuid=True)


def upgrade():
    op.create_table(
        "contribution_plans",
        sa.Column("id", _uuid(), primary_key=True),
        sa.Column(
            "circle_id",
            _uuid(),
            sa.ForeignKey("circles.id", ondelete="RESTRICT"),
            nullable=False,
            unique=True,
        ),
        sa.Column("rules_version", sa.Integer()),
        sa.Column("amount_minor", sa.BigInteger(), nullable=False),
        sa.Column("currency", sa.String(3), nullable=False),
        sa.Column("frequency", sa.String(20), nullable=False),
        sa.Column("timezone", sa.String(64), nullable=False),
        sa.Column("grace_hours", sa.Integer(), nullable=False),
        sa.Column("cycle_count", sa.Integer(), nullable=False),
        sa.Column("starts_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("amount_minor > 0", name="ck_contribution_plans_amount_positive"),
        sa.CheckConstraint("grace_hours >= 0", name="ck_contribution_plans_grace_nonnegative"),
        sa.CheckConstraint("cycle_count >= 1", name="ck_contribution_plans_cycles_positive"),
        sa.CheckConstraint(
            "upper(currency) = currency", name="ck_contribution_plans_currency_uppercase"
        ),
    )
    op.create_table(
        "contribution_cycles",
        sa.Column("id", _uuid(), primary_key=True),
        sa.Column(
            "circle_id", _uuid(), sa.ForeignKey("circles.id", ondelete="RESTRICT"), nullable=False
        ),
        sa.Column(
            "plan_id",
            _uuid(),
            sa.ForeignKey("contribution_plans.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("number", sa.Integer(), nullable=False),
        sa.Column("starts_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("ends_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("status", sa.String(24), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True)),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("circle_id", "number", name="uq_contribution_cycle_circle_number"),
    )
    op.create_index("ix_contribution_cycles_circle_id", "contribution_cycles", ["circle_id"])
    op.create_table(
        "contribution_obligations",
        sa.Column("id", _uuid(), primary_key=True),
        sa.Column(
            "circle_id", _uuid(), sa.ForeignKey("circles.id", ondelete="RESTRICT"), nullable=False
        ),
        sa.Column(
            "cycle_id",
            _uuid(),
            sa.ForeignKey("contribution_cycles.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "membership_id",
            _uuid(),
            sa.ForeignKey("circle_memberships.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("amount_minor", sa.BigInteger(), nullable=False),
        sa.Column("currency", sa.String(3), nullable=False),
        sa.Column("due_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("grace_until", sa.DateTime(timezone=True), nullable=False),
        sa.Column("status", sa.String(24), nullable=False),
        sa.Column("paid_at", sa.DateTime(timezone=True)),
        sa.Column("late_at", sa.DateTime(timezone=True)),
        sa.Column("missed_at", sa.DateTime(timezone=True)),
        sa.Column(
            "payment_intent_id",
            _uuid(),
            sa.ForeignKey("payment_intents.id", ondelete="RESTRICT"),
            unique=True,
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint(
            "cycle_id", "membership_id", name="uq_contribution_obligation_cycle_member"
        ),
        sa.CheckConstraint("amount_minor > 0", name="ck_contribution_obligations_amount_positive"),
        sa.CheckConstraint(
            "upper(currency) = currency", name="ck_contribution_obligations_currency_uppercase"
        ),
    )
    op.create_index(
        "ix_contribution_obligations_circle_id", "contribution_obligations", ["circle_id"]
    )
    op.create_index(
        "ix_contribution_obligations_cycle_id", "contribution_obligations", ["cycle_id"]
    )
    op.create_index(
        "ix_contribution_obligations_membership_id", "contribution_obligations", ["membership_id"]
    )
    op.create_index(
        "ix_contribution_obligations_status_deadline",
        "contribution_obligations",
        ["status", "due_at", "grace_until"],
    )
    op.create_table(
        "contribution_payment_allocations",
        sa.Column("id", _uuid(), primary_key=True),
        sa.Column(
            "obligation_id",
            _uuid(),
            sa.ForeignKey("contribution_obligations.id", ondelete="RESTRICT"),
            nullable=False,
            unique=True,
        ),
        sa.Column(
            "payment_intent_id",
            _uuid(),
            sa.ForeignKey("payment_intents.id", ondelete="RESTRICT"),
            nullable=False,
            unique=True,
        ),
        sa.Column("amount_minor", sa.BigInteger(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("amount_minor > 0", name="ck_contribution_allocations_amount_positive"),
    )
    op.create_table(
        "payout_obligations",
        sa.Column("id", _uuid(), primary_key=True),
        sa.Column(
            "circle_id", _uuid(), sa.ForeignKey("circles.id", ondelete="RESTRICT"), nullable=False
        ),
        sa.Column(
            "cycle_id",
            _uuid(),
            sa.ForeignKey("contribution_cycles.id", ondelete="RESTRICT"),
            nullable=False,
            unique=True,
        ),
        sa.Column(
            "membership_id",
            _uuid(),
            sa.ForeignKey("circle_memberships.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("payout_position", sa.Integer(), nullable=False),
        sa.Column("gross_amount_minor", sa.BigInteger(), nullable=False),
        sa.Column("net_amount_minor", sa.BigInteger(), nullable=False),
        sa.Column("currency", sa.String(3), nullable=False),
        sa.Column("status", sa.String(24), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("completed_at", sa.DateTime(timezone=True)),
        sa.UniqueConstraint(
            "circle_id", "payout_position", name="uq_payout_obligation_circle_position"
        ),
        sa.CheckConstraint("gross_amount_minor > 0", name="ck_payout_obligations_gross_positive"),
        sa.CheckConstraint("net_amount_minor > 0", name="ck_payout_obligations_net_positive"),
    )
    op.create_index("ix_payout_obligations_circle_id", "payout_obligations", ["circle_id"])
    op.create_table(
        "processed_contribution_events",
        sa.Column("event_id", sa.String(64), primary_key=True),
        sa.Column("event_type", sa.String(120), nullable=False),
        sa.Column("processed_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_table(
        "contribution_audits",
        sa.Column("id", _uuid(), primary_key=True),
        sa.Column(
            "circle_id", _uuid(), sa.ForeignKey("circles.id", ondelete="RESTRICT"), nullable=False
        ),
        sa.Column(
            "obligation_id",
            _uuid(),
            sa.ForeignKey("contribution_obligations.id", ondelete="RESTRICT"),
        ),
        sa.Column("action", sa.String(100), nullable=False),
        sa.Column("reason", sa.Text()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_contribution_audits_circle_id", "contribution_audits", ["circle_id"])


def downgrade():
    for name in (
        "contribution_audits",
        "processed_contribution_events",
        "payout_obligations",
        "contribution_payment_allocations",
        "contribution_obligations",
        "contribution_cycles",
        "contribution_plans",
    ):
        op.drop_table(name)
