"""Phase 6: Risk Engine.

Adds a read-only risk assessment domain that scores organizer quality and
security posture from existing data WITHOUT touching wallet/payment/circle
state. Risk assessments are versioned, auditable snapshots. The user's overall
risk_score (0-1) is mirrored onto users.risk_score for cheap gating reads.

Revision ID: 0009
Revises: 0008
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0009"
down_revision = "0008"
branch_labels = None
depends_on = None

RISK_LEVELS = ("low", "medium", "high", "critical")


def upgrade():
    op.add_column(
        "users", sa.Column("risk_score", sa.Float(), nullable=False, server_default="0.0")
    )
    op.create_check_constraint(
        "ck_users_risk_score_range",
        "users",
        "risk_score >= 0.0 AND risk_score <= 1.0",
    )

    op.create_table(
        "risk_policy_versions",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("version", sa.String(24), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("factors", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_by", postgresql.UUID(as_uuid=True), nullable=True),
        sa.UniqueConstraint("version", name="uq_risk_policy_version"),
    )

    op.create_table(
        "risk_assessments",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        ),
        sa.Column("scope", sa.String(40), nullable=False, index=True),
        sa.Column("risk_level", sa.String(16), nullable=False),
        sa.Column("score", sa.Float(), nullable=False),
        sa.Column("policy_version", sa.String(24), nullable=False),
        sa.Column("factors", sa.Text(), nullable=False),
        sa.Column("sample_size", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("confidence", sa.Float(), nullable=False, server_default="0.0"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.UniqueConstraint(
            "user_id", "scope", "policy_version", name="uq_risk_assessment_user_scope_version"
        ),
        sa.CheckConstraint(
            "risk_level IN (" + ",".join(f"'{level}'" for level in RISK_LEVELS) + ")",
            name="ck_risk_level",
        ),
        sa.CheckConstraint("score >= 0.0 AND score <= 1.0", name="ck_risk_score_range"),
        sa.CheckConstraint(
            "confidence >= 0.0 AND confidence <= 1.0", name="ck_risk_confidence_range"
        ),
    )
    op.create_index(
        "ix_risk_assessments_user_created",
        "risk_assessments",
        ["user_id", "created_at", "expires_at"],
    )


def downgrade():
    op.drop_index("ix_risk_assessments_user_created", table_name="risk_assessments")
    op.drop_table("risk_assessments")
    op.drop_table("risk_policy_versions")
    op.drop_column("users", "risk_score")
