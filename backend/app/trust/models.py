"""Outbox model for reliable domain event delivery.

Producers persist an OutboxEvent row in the same transaction as the state
change; the drain worker (app.trust.outbox) then publishes the enclosed
DomainEvent to the in-process bus. `event_id` is unique so redelivery is
idempotent.
"""

import uuid
from datetime import datetime, timezone

from sqlalchemy import Column, DateTime, ForeignKey, Index, Integer, String, Text, text
from sqlalchemy.dialects.postgresql import JSONB, UUID

from app.db.base import Base


class OutboxEvent(Base):
    __tablename__ = "outbox_events"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    event_id = Column(UUID(as_uuid=True), unique=True, nullable=False)
    event_type = Column(String(200), nullable=False, index=True)
    version = Column(Integer, nullable=False, default=1)
    user_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True
    )
    correlation_id = Column(String(100), nullable=True)
    actor = Column(String(100), nullable=False)
    source = Column(String(100), nullable=False)
    reason = Column(Text, nullable=True)
    payload = Column(JSONB, nullable=False, default=dict)
    metadata_ = Column("metadata", JSONB, nullable=False, default=dict)
    occurred_at = Column(DateTime(timezone=True), nullable=False)
    enqueued_at = Column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
    )
    processed_at = Column(DateTime(timezone=True), nullable=True)
    attempts = Column(Integer, nullable=False, default=0)
    last_error = Column(Text, nullable=True)

    __table_args__ = (
        Index(
            "ix_outbox_unprocessed", "processed_at", postgresql_where=text("processed_at IS NULL")
        ),
    )
