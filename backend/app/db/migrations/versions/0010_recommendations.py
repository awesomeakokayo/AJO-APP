"""Phase 7: Recommendation Engine.

Adds the personalization and discovery layer: versioned ranking policies,
recommendation snapshots, and user feedback. Pure read/analyze layer that
consumes Trust, Risk, Circles, Contributions signals — never mutates them.

Revision ID: 0010
Revises: 0009
"""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "0010"
down_revision = "0009"
branch_labels = None
depends_on = None

FEEDBACK_TYPES = (
    "viewed",
    "opened",
    "applied",
    "joined",
    "dismissed",
    "hidden",
)


def upgrade() -> None:
    # --- Versioned ranking policy ---
    op.create_table(
        "recommendation_policies",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("version", sa.String(24), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column("weights", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'")),
        sa.Column("max_results", sa.Integer(), nullable=False, server_default="10"),
        sa.Column("candidate_pool_size", sa.Integer(), nullable=False, server_default="500"),
        sa.Column("max_per_organizer", sa.Integer(), nullable=False, server_default="2"),
        sa.Column("freshness_minutes", sa.Integer(), nullable=False, server_default="30"),
        sa.Column("min_confidence_threshold", sa.Float(), nullable=False, server_default="0.3"),
        sa.Column(
            "diversity_enabled", sa.Boolean(), nullable=False, server_default=sa.text("true")
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_by", postgresql.UUID(as_uuid=True), nullable=True),
        sa.UniqueConstraint("version", name="uq_recommendation_policy_version"),
    )

    # --- Persisted recommendation snapshots (audit/history) ---
    op.create_table(
        "recommendations",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        ),
        sa.Column(
            "circle_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("circles.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        ),
        sa.Column("match_score", sa.SmallInteger(), nullable=False),
        sa.Column("confidence", sa.SmallInteger(), nullable=False),
        sa.Column("rank", sa.SmallInteger(), nullable=False),
        sa.Column("policy_version", sa.String(24), nullable=False),
        sa.Column(
            "reason_codes", postgresql.JSONB(), nullable=False, server_default=sa.text("'[]'")
        ),
        sa.Column("feature_snapshot_hash", sa.String(64), nullable=True),
        sa.Column("generated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("match_score >= 0 AND match_score <= 100", name="ck_match_score_range"),
        sa.CheckConstraint("confidence >= 0 AND confidence <= 100", name="ck_confidence_range"),
        sa.UniqueConstraint(
            "user_id", "circle_id", "policy_version", name="uq_recommendation_user_circle_policy"
        ),
    )
    op.create_index(
        "ix_recommendations_user_generated",
        "recommendations",
        ["user_id", "generated_at", "expires_at"],
    )

    # --- User feedback on recommendations ---
    op.create_table(
        "recommendation_feedback",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        ),
        sa.Column(
            "circle_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("circles.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        ),
        sa.Column(
            "recommendation_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("recommendations.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("feedback_type", sa.String(20), nullable=False),
        sa.Column("reason", sa.String(40), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "feedback_type IN (" + ",".join(f"'{t}'" for t in FEEDBACK_TYPES) + ")",
            name="ck_feedback_type",
        ),
    )
    op.create_index(
        "ix_recommendation_feedback_user_circle",
        "recommendation_feedback",
        ["user_id", "circle_id", "created_at"],
    )


def downgrade() -> None:
    op.drop_index("ix_recommendation_feedback_user_circle", table_name="recommendation_feedback")
    op.drop_table("recommendation_feedback")
    op.drop_index("ix_recommendations_user_generated", table_name="recommendations")
    op.drop_table("recommendations")
    op.drop_table("recommendation_policies")
