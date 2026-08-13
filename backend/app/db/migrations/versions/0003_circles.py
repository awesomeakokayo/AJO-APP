"""cooperative circles domain

Revision ID: 0003
Revises: 0002
Create Date: 2026-08-06 09:00:00.000000
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0003"
down_revision: Union[str, None] = "0002"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _enums() -> list[str]:
    return [
        "circle_type",
        "circle_status",
        "circle_member_role",
        "circle_member_status",
        "circle_invitation_status",
        "circle_join_request_status",
        "contribution_frequency",
        "payout_order",
        "contribution_schedule_status",
    ]


def upgrade() -> None:
    op.create_table(
        "circles",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("name", sa.String(80), nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("type", sa.Enum("private", "public", name="circle_type"), nullable=False),
        sa.Column(
            "status",
            sa.Enum(
                "draft",
                "forming",
                "ready",
                "active",
                "completed",
                "cancelled",
                "archived",
                name="circle_status",
            ),
            nullable=False,
        ),
        sa.Column(
            "organizer_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("currency", sa.String(3), nullable=False),
        sa.Column("contribution_amount", sa.Numeric(18, 2), nullable=False),
        sa.Column(
            "frequency",
            sa.Enum("weekly", "biweekly", "monthly", "quarterly", name="contribution_frequency"),
            nullable=False,
        ),
        sa.Column("min_members", sa.Integer(), nullable=False),
        sa.Column("max_members", sa.Integer(), nullable=False),
        sa.Column(
            "payout_order",
            sa.Enum("entry_order", "organizer", "random", name="payout_order"),
            nullable=False,
        ),
        sa.Column("rules_version", sa.Integer(), nullable=True),
        sa.Column("started_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("completed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("trust_minimum", sa.Integer(), nullable=False),
        sa.Column("settings_ref", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("min_members <= max_members", name="ck_circles_min_le_max"),
        sa.CheckConstraint("min_members >= 2", name="ck_circles_min_members_floor"),
        sa.CheckConstraint("max_members <= 500", name="ck_circles_max_members_ceiling"),
        sa.CheckConstraint("trust_minimum >= 0", name="ck_circles_trust_minimum"),
    )
    op.create_index("ix_circles_status", "circles", ["status"])
    op.create_index("ix_circles_organizer_id", "circles", ["organizer_id"])
    op.create_index("ix_circles_organizer_status", "circles", ["organizer_id", "status"])

    op.create_table(
        "circle_memberships",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "circle_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("circles.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "role", sa.Enum("organizer", "member", name="circle_member_role"), nullable=False
        ),
        sa.Column(
            "status",
            sa.Enum(
                "invited",
                "requested",
                "approved",
                "pending",
                "active",
                "left",
                "removed",
                "rejected",
                "completed",
                name="circle_member_status",
            ),
            nullable=False,
        ),
        sa.Column("joined_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("contributed_cycles", sa.Integer(), nullable=False),
        sa.Column("payout_received_count", sa.Integer(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("circle_id", "user_id", name="uq_membership_circle_user"),
        sa.CheckConstraint("contributed_cycles >= 0", name="ck_membership_contributed_cycles"),
        sa.CheckConstraint(
            "payout_received_count >= 0", name="ck_membership_payout_received_count"
        ),
    )
    op.create_index("ix_circle_memberships_circle_id", "circle_memberships", ["circle_id"])
    op.create_index("ix_circle_memberships_user_id", "circle_memberships", ["user_id"])
    op.create_index("ix_circle_memberships_status", "circle_memberships", ["status"])
    op.create_index("ix_membership_status_circle", "circle_memberships", ["circle_id", "status"])

    op.create_table(
        "circle_invitations",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "circle_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("circles.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "inviter_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("invitee_email", sa.String(255), nullable=True),
        sa.Column(
            "invitee_user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column(
            "code",
            sa.String(8),
            nullable=False,
        ),
        sa.Column(
            "status",
            sa.Enum("active", "expired", "cancelled", "used", name="circle_invitation_status"),
            nullable=False,
        ),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("redeemed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_circle_invitations_circle_id", "circle_invitations", ["circle_id"])
    op.create_index("ix_circle_invitations_inviter_id", "circle_invitations", ["inviter_id"])
    op.create_index("ix_circle_invitations_invitee_email", "circle_invitations", ["invitee_email"])
    op.create_index("ix_circle_invitations_code", "circle_invitations", ["code"], unique=True)
    op.create_index("ix_circle_invitations_status", "circle_invitations", ["status"])

    op.create_table(
        "circle_join_requests",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "circle_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("circles.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "status",
            sa.Enum(
                "requested",
                "approved",
                "rejected",
                "waitlisted",
                "accepted",
                name="circle_join_request_status",
            ),
            nullable=False,
        ),
        sa.Column("message", sa.Text(), nullable=True),
        sa.Column(
            "decided_by",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("decided_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("circle_id", "user_id", name="uq_join_request_circle_user"),
    )
    op.create_index("ix_circle_join_requests_circle_id", "circle_join_requests", ["circle_id"])
    op.create_index("ix_circle_join_requests_user_id", "circle_join_requests", ["user_id"])
    op.create_index("ix_circle_join_requests_status", "circle_join_requests", ["status"])

    op.create_table(
        "circle_rules",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "circle_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("circles.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("contribution_amount", sa.Numeric(18, 2), nullable=False),
        sa.Column(
            "frequency",
            sa.Enum("weekly", "biweekly", "monthly", "quarterly", name="contribution_frequency"),
            nullable=False,
        ),
        sa.Column(
            "payout_order",
            sa.Enum("entry_order", "organizer", "random", name="payout_order"),
            nullable=False,
        ),
        sa.Column("payout_after_cycles", sa.Integer(), nullable=False),
        sa.Column("auto_withdraw", sa.Boolean(), nullable=False),
        sa.Column(
            "created_by",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("circle_id", "version", name="uq_circle_rules_circle_version"),
        sa.CheckConstraint("payout_after_cycles >= 1", name="ck_rules_payout_after_cycles"),
    )
    op.create_index("ix_circle_rules_circle_id", "circle_rules", ["circle_id"])

    op.create_table(
        "contribution_schedules",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "circle_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("circles.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "membership_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("circle_memberships.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("cycle", sa.Integer(), nullable=False),
        sa.Column("due_date", sa.DateTime(timezone=True), nullable=False),
        sa.Column("amount", sa.Numeric(18, 2), nullable=False),
        sa.Column(
            "status",
            sa.Enum(
                "scheduled",
                "partially_paid",
                "completed",
                "skipped",
                name="contribution_schedule_status",
            ),
            nullable=False,
        ),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("membership_id", "cycle", name="uq_schedule_membership_cycle"),
        sa.CheckConstraint("cycle >= 1", name="ck_schedule_cycle"),
    )
    op.create_index("ix_contribution_schedules_circle_id", "contribution_schedules", ["circle_id"])
    op.create_index(
        "ix_contribution_schedules_membership_id", "contribution_schedules", ["membership_id"]
    )
    op.create_index("ix_contribution_schedules_due_date", "contribution_schedules", ["due_date"])
    op.create_index("ix_contribution_schedules_status", "contribution_schedules", ["status"])

    op.create_table(
        "circle_activities",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "circle_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("circles.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "actor_user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("activity_type", sa.String(80), nullable=False),
        sa.Column("message", sa.String(500), nullable=False),
        sa.Column("details", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_circle_activities_circle_id", "circle_activities", ["circle_id"])
    op.create_index("ix_circle_activities_actor_user_id", "circle_activities", ["actor_user_id"])
    op.create_index("ix_circle_activities_activity_type", "circle_activities", ["activity_type"])
    op.create_index("ix_activity_circle_created", "circle_activities", ["circle_id", "created_at"])

    op.create_table(
        "circle_settings",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "circle_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("circles.id", ondelete="CASCADE"),
            nullable=False,
            unique=True,
        ),
        sa.Column("notify_on_join_request", sa.Boolean(), nullable=False),
        sa.Column("require_organizer_payout_approval", sa.Boolean(), nullable=False),
        sa.Column("auto_approve_join_requests", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_circle_settings_circle_id", "circle_settings", ["circle_id"])

    op.create_table(
        "circle_audits",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "circle_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("circles.id", ondelete="CASCADE"),
            nullable=False,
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
    op.create_index("ix_circle_audits_circle_id", "circle_audits", ["circle_id"])
    op.create_index("ix_circle_audits_actor_user_id", "circle_audits", ["actor_user_id"])
    op.create_index("ix_circle_audits_action", "circle_audits", ["action"])
    op.create_index("ix_circle_audits_correlation_id", "circle_audits", ["correlation_id"])
    op.create_index("ix_circle_audits_circle_created", "circle_audits", ["circle_id", "created_at"])


def downgrade() -> None:
    for table in (
        "circle_audits",
        "circle_settings",
        "circle_activities",
        "contribution_schedules",
        "circle_rules",
        "circle_join_requests",
        "circle_invitations",
        "circle_memberships",
        "circles",
    ):
        op.drop_table(table)

    for name in _enums():
        sa.Enum(name=name).drop(op.get_bind(), checkfirst=True)
