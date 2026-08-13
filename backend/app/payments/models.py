"""Payments persistence models (Phase 4 bounded context).

Eight tables implement the external payment lifecycle:

    * payment_intents        – business intention to collect money (NOT money itself)
    * payment_attempts       – one provider attempt per intent; history preserved
    * payment_methods        – normalized stored methods / bank-transfer instructions
    * provider_transactions  – provider-side facts mirrored for reconciliation
    * webhook_events         – persisted before processing; idempotent delivery
    * refunds                – separate lifecycle from the original payment
    * payment_reconciliations– durable read-only sweep records
    * payment_audits         – audit trail for every payment mutation

Design rules inherited from the wallet ledger: financial history is
append-mostly (FKs RESTRICT on children), balances NEVER live here (the wallet
ledger stays authoritative), and secrets never persist anywhere (no card data,
no CVV, no credentials; provider tokens/references only).
"""

import uuid
from datetime import datetime, timezone

from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    Column,
    DateTime,
    Enum,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID

from app.db.base import Base


def _uuid() -> uuid.UUID:
    return uuid.uuid4()


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class PaymentIntent(Base):
    __tablename__ = "payment_intents"

    id = Column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    user_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True
    )
    wallet_id = Column(
        UUID(as_uuid=True), ForeignKey("wallets.id", ondelete="SET NULL"), nullable=True, index=True
    )
    amount_minor = Column(BigInteger, nullable=False)
    currency = Column(String(3), nullable=False)
    purpose = Column(String(60), nullable=False)
    reference = Column(String(100), nullable=True)
    status = Column(
        Enum(
            "created",
            "pending",
            "processing",
            "succeeded",
            "failed",
            "expired",
            "cancelled",
            "unknown",
            name="payment_intent_status",
        ),
        nullable=False,
        default="created",
    )
    idempotency_key = Column(String(255), nullable=True)
    provider = Column(String(60), nullable=True)
    metadata_ = Column(
        "metadata", JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )
    created_at = Column(DateTime(timezone=True), nullable=False, default=_utcnow)
    updated_at = Column(DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow)
    expires_at = Column(DateTime(timezone=True), nullable=True)
    succeeded_at = Column(DateTime(timezone=True), nullable=True)
    failed_at = Column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        CheckConstraint("amount_minor > 0", name="ck_payment_intents_amount_positive"),
        CheckConstraint("upper(currency) = currency", name="ck_payment_intents_currency_uppercase"),
        CheckConstraint(
            "status IN ('created','pending','processing','succeeded','failed',"
            "'expired','cancelled','unknown')",
            name="ck_payment_intents_status",
        ),
        CheckConstraint(
            "purpose IN ('wallet_funding','circle_contribution','payout','other')",
            name="ck_payment_intents_purpose",
        ),
        Index(
            "uq_payment_intents_idempotency_key",
            "idempotency_key",
            unique=True,
            postgresql_where=text("idempotency_key IS NOT NULL"),
        ),
        Index("ix_payment_intents_user_status", "user_id", "status"),
        Index(
            "uq_payment_intents_reference",
            "reference",
            unique=True,
            postgresql_where=text("reference IS NOT NULL"),
        ),
    )

    def __repr__(self) -> str:  # pragma: no cover - debug helper
        return f"<PaymentIntent {self.id} {self.status} {self.amount_minor} {self.currency}>"


class PaymentAttempt(Base):
    __tablename__ = "payment_attempts"

    id = Column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    payment_intent_id = Column(
        UUID(as_uuid=True),
        ForeignKey("payment_intents.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    provider = Column(String(60), nullable=False)
    provider_reference = Column(String(200), nullable=True)
    method_type = Column(Enum("card", "bank_transfer", name="payment_method_type"), nullable=False)
    status = Column(
        Enum(
            "created",
            "pending",
            "processing",
            "succeeded",
            "failed",
            "abandoned",
            "unknown",
            name="payment_attempt_status",
        ),
        nullable=False,
        default="created",
    )
    amount_minor = Column(BigInteger, nullable=False)
    currency = Column(String(3), nullable=False)
    idempotency_key = Column(String(255), nullable=True)
    error_code = Column(String(100), nullable=True)
    error_message = Column(Text, nullable=True)
    request_metadata = Column(
        JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )
    response_metadata = Column(
        JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )
    created_at = Column(DateTime(timezone=True), nullable=False, default=_utcnow)
    updated_at = Column(DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow)
    started_at = Column(DateTime(timezone=True), nullable=True)
    completed_at = Column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        CheckConstraint("amount_minor > 0", name="ck_payment_attempts_amount_positive"),
        CheckConstraint(
            "upper(currency) = currency", name="ck_payment_attempts_currency_uppercase"
        ),
        CheckConstraint(
            "status IN ('created','pending','processing','succeeded','failed',"
            "'abandoned','unknown')",
            name="ck_payment_attempts_status",
        ),
        Index(
            "uq_payment_attempts_provider_reference",
            "provider",
            "provider_reference",
            unique=True,
            postgresql_where=text("provider_reference IS NOT NULL"),
        ),
        Index("ix_payment_attempts_intent_created", "payment_intent_id", "created_at"),
    )

    def __repr__(self) -> str:  # pragma: no cover - debug helper
        return f"<PaymentAttempt {self.provider} {self.status}>"


class PaymentMethod(Base):
    __tablename__ = "payment_methods"

    id = Column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    user_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    method_type = Column(
        Enum("card", "bank_transfer", name="payment_method_type"), nullable=False, index=True
    )
    provider = Column(String(60), nullable=False)
    provider_reference = Column(String(200), nullable=True)
    # Safe display hint only (last4 / account tail). Never full PAN, never CVV.
    display = Column(String(80), nullable=True)
    status = Column(
        Enum("active", "inactive", name="payment_method_status"), nullable=False, default="active"
    )
    # Bank-transfer instructions: virtual account fields (provider-issued).
    account_number = Column(String(20), nullable=True)
    bank_code = Column(String(20), nullable=True)
    account_name = Column(String(120), nullable=True)
    expires_at = Column(DateTime(timezone=True), nullable=True)
    metadata_ = Column(
        "metadata", JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )
    created_at = Column(DateTime(timezone=True), nullable=False, default=_utcnow)
    updated_at = Column(DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow)

    __table_args__ = (
        CheckConstraint("status IN ('active','inactive')", name="ck_payment_methods_status"),
        Index("ix_payment_methods_user_type", "user_id", "method_type"),
    )

    def __repr__(self) -> str:  # pragma: no cover - debug helper
        return f"<PaymentMethod {self.method_type} {self.provider}>"


class ProviderTransaction(Base):
    __tablename__ = "provider_transactions"

    id = Column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    payment_attempt_id = Column(
        UUID(as_uuid=True),
        ForeignKey("payment_attempts.id", ondelete="RESTRICT"),
        nullable=True,
        index=True,
    )
    provider = Column(String(60), nullable=False)
    provider_reference = Column(String(200), nullable=False)
    status = Column(String(60), nullable=False)  # provider's own status string, preserved
    amount_minor = Column(BigInteger, nullable=False)
    currency = Column(String(3), nullable=False)
    paid_at = Column(DateTime(timezone=True), nullable=True)
    metadata_ = Column(
        "metadata", JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )
    created_at = Column(DateTime(timezone=True), nullable=False, default=_utcnow)
    updated_at = Column(DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow)

    __table_args__ = (
        CheckConstraint("amount_minor > 0", name="ck_provider_transactions_amount_positive"),
        CheckConstraint(
            "upper(currency) = currency", name="ck_provider_transactions_currency_uppercase"
        ),
        Index(
            "uq_provider_transactions_provider_ref",
            "provider",
            "provider_reference",
            unique=True,
        ),
        Index("ix_provider_transactions_provider_paid", "provider", "paid_at"),
    )

    def __repr__(self) -> str:  # pragma: no cover - debug helper
        return f"<ProviderTransaction {self.provider} {self.status}>"


class WebhookEvent(Base):
    __tablename__ = "webhook_events"

    id = Column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    provider = Column(String(60), nullable=False, index=True)
    provider_event_id = Column(String(200), nullable=True)
    event_type = Column(String(120), nullable=True)
    signature_verified = Column(Boolean, nullable=False, default=False)
    processing_status = Column(
        Enum("pending", "processed", "failed", "skipped", name="webhook_processing_status"),
        nullable=False,
        default="pending",
    )
    received_at = Column(DateTime(timezone=True), nullable=False, default=_utcnow)
    processed_at = Column(DateTime(timezone=True), nullable=True)
    attempt_count = Column(Integer, nullable=False, default=0)
    payment_reference = Column(String(200), nullable=True, index=True)
    payload_hash = Column(String(64), nullable=False)
    error_code = Column(String(100), nullable=True)
    metadata_ = Column(
        "metadata", JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )

    __table_args__ = (
        CheckConstraint(
            "signature_verified IN (true, false)",
            name="ck_webhook_events_signature_verified",
        ),
        Index(
            "uq_webhook_events_provider_event",
            "provider",
            "provider_event_id",
            unique=True,
            postgresql_where=text("provider_event_id IS NOT NULL"),
        ),
        Index("ix_webhook_events_status", "processing_status"),
    )

    def __repr__(self) -> str:  # pragma: no cover - debug helper
        return f"<WebhookEvent {self.provider} {self.processing_status}>"


class Refund(Base):
    __tablename__ = "refunds"

    id = Column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    payment_intent_id = Column(
        UUID(as_uuid=True),
        ForeignKey("payment_intents.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    payment_attempt_id = Column(
        UUID(as_uuid=True),
        ForeignKey("payment_attempts.id", ondelete="RESTRICT"),
        nullable=True,
        index=True,
    )
    provider = Column(String(60), nullable=False)
    provider_reference = Column(String(200), nullable=True)
    amount_minor = Column(BigInteger, nullable=False)
    currency = Column(String(3), nullable=False)
    status = Column(
        Enum("requested", "processing", "succeeded", "failed", name="refund_status"),
        nullable=False,
        default="requested",
    )
    reason = Column(String(500), nullable=True)
    # Plain UUID link to the wallet ledger transaction (no cross-context FK).
    ledger_transaction_id = Column(UUID(as_uuid=True), nullable=True)
    idempotency_key = Column(String(255), nullable=True)
    metadata_ = Column(
        "metadata", JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )
    created_at = Column(DateTime(timezone=True), nullable=False, default=_utcnow)
    updated_at = Column(DateTime(timezone=True), nullable=False, default=_utcnow, onupdate=_utcnow)
    completed_at = Column(DateTime(timezone=True), nullable=True)

    __table_args__ = (
        CheckConstraint("amount_minor > 0", name="ck_refunds_amount_positive"),
        CheckConstraint("upper(currency) = currency", name="ck_refunds_currency_uppercase"),
        CheckConstraint(
            "status IN ('requested','processing','succeeded','failed')",
            name="ck_refunds_status",
        ),
        Index(
            "uq_refunds_idempotency_key",
            "idempotency_key",
            unique=True,
            postgresql_where=text("idempotency_key IS NOT NULL"),
        ),
        Index(
            "uq_refunds_provider_reference",
            "provider",
            "provider_reference",
            unique=True,
            postgresql_where=text("provider_reference IS NOT NULL"),
        ),
        Index("ix_refunds_intent_status", "payment_intent_id", "status"),
    )

    def __repr__(self) -> str:  # pragma: no cover - debug helper
        return f"<Refund {self.status} {self.amount_minor} {self.currency}>"


class PaymentReconciliation(Base):
    __tablename__ = "payment_reconciliations"

    id = Column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    provider = Column(String(60), nullable=True, index=True)
    scope = Column(String(60), nullable=False)
    status = Column(
        Enum("running", "completed", "failed", name="payment_reconciliation_status"),
        nullable=False,
        default="running",
    )
    findings = Column(JSONB, nullable=False, default=list, server_default=text("'[]'::jsonb"))
    summary = Column(JSONB, nullable=True, server_default=text("'{}'::jsonb"))
    started_at = Column(DateTime(timezone=True), nullable=False, default=_utcnow)
    finished_at = Column(DateTime(timezone=True), nullable=True)

    def __repr__(self) -> str:  # pragma: no cover - debug helper
        return f"<PaymentReconciliation {self.scope} {self.status}>"


class PaymentAudit(Base):
    __tablename__ = "payment_audits"

    id = Column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    user_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True
    )
    payment_intent_id = Column(UUID(as_uuid=True), nullable=True, index=True)
    actor_user_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True
    )
    action = Column(String(100), nullable=False, index=True)
    entity_type = Column(String(80), nullable=False)
    entity_id = Column(UUID(as_uuid=True), nullable=True)
    reason = Column(String(500), nullable=True)
    details = Column(Text, nullable=True)
    correlation_id = Column(String(100), nullable=True, index=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=_utcnow)

    __table_args__ = (Index("ix_payment_audits_intent_created", "payment_intent_id", "created_at"),)

    def __repr__(self) -> str:  # pragma: no cover - debug helper
        return f"<PaymentAudit {self.action} intent={self.payment_intent_id}>"
