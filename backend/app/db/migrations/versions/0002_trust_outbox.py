"""trust enrichment and outbox

Revision ID: 0002
Revises: 0001
Create Date: 2026-08-06 08:00:00.000000
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0002"
down_revision: Union[str, None] = "0001"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Enrich trust_events with versioned-envelope and score-delta fields.
    op.add_column(
        "trust_events",
        sa.Column("event_version", sa.Integer(), nullable=False, server_default="1"),
    )
    op.add_column("trust_events", sa.Column("previous_score", sa.Float(), nullable=True))
    op.add_column("trust_events", sa.Column("new_score", sa.Float(), nullable=True))
    op.add_column("trust_events", sa.Column("source", sa.String(100), nullable=True))
    op.add_column("trust_events", sa.Column("correlation_id", sa.String(100), nullable=True))
    op.add_column(
        "trust_events", sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.add_column("trust_events", sa.Column("metadata", sa.Text(), nullable=True))
    op.create_index("ix_trust_events_correlation_id", "trust_events", ["correlation_id"])

    # Reliable event delivery outbox.
    op.create_table(
        "outbox_events",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("event_id", postgresql.UUID(as_uuid=True), unique=True, nullable=False),
        sa.Column("event_type", sa.String(200), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False, server_default="1"),
        sa.Column(
            "user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
            nullable=True,
        ),
        sa.Column("correlation_id", sa.String(100), nullable=True),
        sa.Column("actor", sa.String(100), nullable=False),
        sa.Column("source", sa.String(100), nullable=False),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column(
            "payload", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")
        ),
        sa.Column(
            "metadata", postgresql.JSONB(), nullable=False, server_default=sa.text("'{}'::jsonb")
        ),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("enqueued_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("processed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("attempts", sa.Integer(), nullable=False, server_default="0"),
        sa.Column("last_error", sa.Text(), nullable=True),
    )
    op.create_index("ix_outbox_events_event_type", "outbox_events", ["event_type"])
    op.create_index("ix_outbox_events_user_id", "outbox_events", ["user_id"])
    op.create_index(
        "ix_outbox_unprocessed",
        "outbox_events",
        ["processed_at"],
        postgresql_where=sa.text("processed_at IS NULL"),
    )


def downgrade() -> None:
    op.drop_index("ix_outbox_unprocessed", table_name="outbox_events")
    op.drop_index("ix_outbox_events_user_id", table_name="outbox_events")
    op.drop_index("ix_outbox_events_event_type", table_name="outbox_events")
    op.drop_table("outbox_events")

    op.drop_index("ix_trust_events_correlation_id", table_name="trust_events")
    op.drop_column("trust_events", "metadata")
    op.drop_column("trust_events", "occurred_at")
    op.drop_column("trust_events", "correlation_id")
    op.drop_column("trust_events", "source")
    op.drop_column("trust_events", "new_score")
    op.drop_column("trust_events", "previous_score")
    op.drop_column("trust_events", "event_version")
