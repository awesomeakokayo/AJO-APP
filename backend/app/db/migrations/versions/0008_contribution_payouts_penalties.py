"""Add payout funding allocations, penalties, and payout/obligation timestamps.

Revision ID: 0008
Revises: 0007
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0008"
down_revision = "0007"
branch_labels = None
depends_on = None


def _uuid():
    return postgresql.UUID(as_uuid=True)


def upgrade():
    op.add_column(
        "contribution_obligations",
        sa.Column("recovered_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "payout_obligations", sa.Column("eligible_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.add_column(
        "payout_obligations", sa.Column("initiated_at", sa.DateTime(timezone=True), nullable=True)
    )

    op.create_table(
        "payout_funding_allocations",
        sa.Column("id", _uuid(), primary_key=True),
        sa.Column(
            "payout_obligation_id",
            _uuid(),
            sa.ForeignKey("payout_obligations.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "cycle_id",
            _uuid(),
            sa.ForeignKey("contribution_cycles.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "contribution_obligation_id",
            _uuid(),
            sa.ForeignKey("contribution_obligations.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "contributor_membership_id",
            _uuid(),
            sa.ForeignKey("circle_memberships.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "recipient_membership_id",
            _uuid(),
            sa.ForeignKey("circle_memberships.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("expected_amount_minor", sa.BigInteger(), nullable=False),
        sa.Column("transferred_amount_minor", sa.BigInteger(), nullable=False),
        sa.Column(
            "wallet_transaction_id",
            _uuid(),
            sa.ForeignKey("transactions.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("status", sa.String(24), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("transferred_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint(
            "payout_obligation_id",
            "contribution_obligation_id",
            name="uq_payout_allocation_payout_obligation",
        ),
        sa.CheckConstraint(
            "expected_amount_minor > 0", name="ck_payout_allocations_expected_positive"
        ),
        sa.CheckConstraint(
            "transferred_amount_minor >= 0", name="ck_payout_allocations_transferred_nonnegative"
        ),
    )
    op.create_index(
        "ix_payout_funding_allocations_payout_obligation_id",
        "payout_funding_allocations",
        ["payout_obligation_id"],
    )
    op.create_index(
        "ix_payout_funding_allocations_cycle_id", "payout_funding_allocations", ["cycle_id"]
    )
    op.create_index(
        "ix_payout_funding_allocations_contributor_membership_id",
        "payout_funding_allocations",
        ["contributor_membership_id"],
    )
    op.create_index(
        "ix_payout_funding_allocations_recipient_membership_id",
        "payout_funding_allocations",
        ["recipient_membership_id"],
    )

    op.create_table(
        "contribution_penalties",
        sa.Column("id", _uuid(), primary_key=True),
        sa.Column(
            "circle_id", _uuid(), sa.ForeignKey("circles.id", ondelete="RESTRICT"), nullable=False
        ),
        sa.Column(
            "obligation_id",
            _uuid(),
            sa.ForeignKey("contribution_obligations.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "membership_id",
            _uuid(),
            sa.ForeignKey("circle_memberships.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("penalty_type", sa.String(24), nullable=False),
        sa.Column("amount_minor", sa.BigInteger(), nullable=False),
        sa.Column("status", sa.String(24), nullable=False),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column("applied_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("waived_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("waived_by", _uuid(), nullable=True),
        sa.Column("waived_amount_minor", sa.BigInteger(), nullable=False),
        sa.Column("remaining_amount_minor", sa.BigInteger(), nullable=False),
        sa.UniqueConstraint(
            "obligation_id", "penalty_type", name="uq_contribution_penalty_obligation_type"
        ),
        sa.CheckConstraint(
            "amount_minor >= 0", name="ck_contribution_penalties_amount_nonnegative"
        ),
        sa.CheckConstraint(
            "remaining_amount_minor >= 0", name="ck_contribution_penalties_remaining_nonnegative"
        ),
        sa.CheckConstraint(
            "waived_amount_minor >= 0", name="ck_contribution_penalties_waived_nonnegative"
        ),
    )
    op.create_index("ix_contribution_penalties_circle_id", "contribution_penalties", ["circle_id"])
    op.create_index(
        "ix_contribution_penalties_membership_id", "contribution_penalties", ["membership_id"]
    )


def downgrade():
    op.drop_table("contribution_penalties")
    op.drop_table("payout_funding_allocations")
    op.drop_column("payout_obligations", "initiated_at")
    op.drop_column("payout_obligations", "eligible_at")
    op.drop_column("contribution_obligations", "recovered_at")
