"""initial_schema

Revision ID: 0001
Revises:
Create Date: 2026-07-30 05:15:00.000000
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0001"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "users",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("full_name", sa.String(255), nullable=False),
        sa.Column("phone", sa.String(20), unique=True, nullable=False, index=True),
        sa.Column("email", sa.String(255), unique=True, nullable=False, index=True),
        sa.Column("phone_verified_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("email_verified_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column(
            "status",
            sa.Enum(
                "pending_verification",
                "active",
                "suspended",
                "banned",
                "deactivated",
                name="user_status",
            ),
            nullable=False,
            server_default="pending_verification",
        ),
        sa.Column("failed_login_attempts", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("locked_until", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "status IN ('pending_verification', 'active', 'suspended', 'banned', 'deactivated')",
            name="ck_user_status",
        ),
    )

    op.create_table(
        "credentials",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        ),
        sa.Column(
            "credential_type",
            sa.Enum("password", "pin", name="credential_type"),
            nullable=False,
        ),
        sa.Column("hash", sa.Text(), nullable=False),
        sa.Column("hash_algo_version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("user_id", "credential_type", name="uq_user_credential_type"),
    )

    op.create_table(
        "devices",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        ),
        sa.Column("device_fingerprint", sa.String(512), nullable=False),
        sa.Column("first_seen_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("last_seen_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "status",
            sa.Enum(
                "unrecognized",
                "pending_trust",
                "trusted",
                "revoked",
                name="device_status",
            ),
            nullable=False,
            server_default="unrecognized",
        ),
        sa.CheckConstraint(
            "status IN ('unrecognized', 'pending_trust', 'trusted', 'revoked')",
            name="ck_device_status",
        ),
    )

    op.create_table(
        "refresh_tokens",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        ),
        sa.Column(
            "device_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("devices.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("token_hash", sa.String(128), unique=True, nullable=False),
        sa.Column("family_id", postgresql.UUID(as_uuid=True), nullable=False, index=True),
        sa.Column("issued_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column(
            "status",
            sa.Enum(
                "active",
                "rotated",
                "revoked",
                "expired",
                name="refresh_token_status",
            ),
            nullable=False,
            server_default="active",
        ),
        sa.Column("replaced_by", postgresql.UUID(as_uuid=True), nullable=True),
        sa.CheckConstraint(
            "status IN ('active', 'rotated', 'revoked', 'expired')",
            name="ck_refresh_token_status",
        ),
    )

    op.create_table(
        "verifications",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        ),
        sa.Column(
            "verification_type",
            sa.Enum(
                "phone",
                "email",
                "nin",
                "bvn",
                "face",
                "bank",
                name="verification_type",
            ),
            nullable=False,
        ),
        sa.Column("provider", sa.String(100), nullable=True),
        sa.Column("provider_reference", sa.String(255), nullable=True),
        sa.Column(
            "status",
            sa.Enum(
                "not_started",
                "pending",
                "verified",
                "failed",
                "expired",
                name="verification_status",
            ),
            nullable=False,
            server_default="not_started",
        ),
        sa.Column("verified_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("raw_response_ref", sa.String(255), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "status IN ('not_started', 'pending', 'verified', 'failed', 'expired')",
            name="ck_verification_status",
        ),
    )

    op.create_table(
        "audit_logs",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
            index=True,
        ),
        sa.Column("action", sa.String(100), nullable=False, index=True),
        sa.Column("metadata", sa.Text(), nullable=True),
        sa.Column("ip_address", sa.String(45), nullable=True),
        sa.Column("request_id", sa.String(100), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )

    op.create_table(
        "trust_profiles",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
            unique=True,
        ),
        sa.Column("identity_confidence", sa.Float(), nullable=False, server_default="0.0"),
        sa.Column("contribution_reliability", sa.Float(), nullable=False, server_default="0.0"),
        sa.Column("community_rating", sa.Float(), nullable=False, server_default="0.0"),
        sa.Column("organizer_rating", sa.Float(), nullable=False, server_default="0.0"),
        sa.Column("financial_stability", sa.Float(), nullable=False, server_default="0.0"),
        sa.Column("overall_trust_index", sa.Float(), nullable=False, server_default="0.0"),
        sa.Column("trust_level", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("last_recalculated_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("trust_level >= 0 AND trust_level <= 5", name="ck_trust_level_range"),
        sa.CheckConstraint(
            "identity_confidence >= 0.0 AND identity_confidence <= 1.0",
            name="ck_identity_confidence_range",
        ),
    )

    op.create_table(
        "trust_events",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        ),
        sa.Column("event_type", sa.String(100), nullable=False),
        sa.Column(
            "direction",
            sa.Enum("increase", "decrease", name="trust_direction"),
            nullable=False,
        ),
        sa.Column("weight", sa.Float(), nullable=False, server_default="0.0"),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column("related_entity_ref", sa.String(255), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )

    op.create_table(
        "security_events",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        ),
        sa.Column("event_type", sa.String(100), nullable=False),
        sa.Column(
            "triggered_step_up",
            sa.Enum("pending", "completed", "bypassed", name="step_up_status"),
            nullable=False,
            server_default="pending",
        ),
        sa.Column("metadata", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("resolved_at", sa.DateTime(timezone=True), nullable=True),
    )

    op.create_table(
        "roles",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("name", sa.String(100), unique=True, nullable=False),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
    )

    op.create_table(
        "user_roles",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
            index=True,
        ),
        sa.Column(
            "role_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("roles.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("assigned_at", sa.DateTime(timezone=True), nullable=False),
    )


def downgrade() -> None:
    op.drop_table("user_roles")
    op.drop_table("roles")
    op.drop_table("security_events")
    op.drop_table("trust_events")
    op.drop_table("trust_profiles")
    op.drop_table("audit_logs")
    op.drop_table("verifications")
    op.drop_table("refresh_tokens")
    op.drop_table("devices")
    op.drop_table("credentials")

    sa.Enum(name="user_status").drop(op.get_bind(), checkfirst=False)
    sa.Enum(name="credential_type").drop(op.get_bind(), checkfirst=False)
    sa.Enum(name="device_status").drop(op.get_bind(), checkfirst=False)
    sa.Enum(name="refresh_token_status").drop(op.get_bind(), checkfirst=False)
    sa.Enum(name="verification_type").drop(op.get_bind(), checkfirst=False)
    sa.Enum(name="verification_status").drop(op.get_bind(), checkfirst=False)
    sa.Enum(name="trust_direction").drop(op.get_bind(), checkfirst=False)
    sa.Enum(name="step_up_status").drop(op.get_bind(), checkfirst=False)

    op.drop_table("users")
