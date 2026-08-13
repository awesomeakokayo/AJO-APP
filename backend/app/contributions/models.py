"""Immutable plan snapshots and contribution business obligations.

Amounts are integer minor units. These records describe obligations only;
wallet and payment contexts remain authoritative for money movement.
"""

import uuid
from datetime import datetime, timezone

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    Column,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import UUID

from app.db.base import Base


def _uuid():
    return uuid.uuid4()


def _now():
    return datetime.now(timezone.utc)


class ContributionPlan(Base):
    __tablename__ = "contribution_plans"
    id = Column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    circle_id = Column(
        UUID(as_uuid=True),
        ForeignKey("circles.id", ondelete="RESTRICT"),
        nullable=False,
        unique=True,
    )
    rules_version = Column(Integer, nullable=True)
    amount_minor = Column(BigInteger, nullable=False)
    currency = Column(String(3), nullable=False)
    frequency = Column(String(20), nullable=False)
    timezone = Column(String(64), nullable=False, default="Africa/Lagos")
    grace_hours = Column(Integer, nullable=False, default=24)
    cycle_count = Column(Integer, nullable=False)
    starts_at = Column(DateTime(timezone=True), nullable=False)
    created_at = Column(DateTime(timezone=True), nullable=False, default=_now)
    __table_args__ = (
        CheckConstraint("amount_minor > 0", name="ck_contribution_plans_amount_positive"),
        CheckConstraint("grace_hours >= 0", name="ck_contribution_plans_grace_nonnegative"),
        CheckConstraint("cycle_count >= 1", name="ck_contribution_plans_cycles_positive"),
        CheckConstraint(
            "upper(currency) = currency", name="ck_contribution_plans_currency_uppercase"
        ),
    )


class ContributionCycle(Base):
    __tablename__ = "contribution_cycles"
    id = Column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    circle_id = Column(
        UUID(as_uuid=True),
        ForeignKey("circles.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    plan_id = Column(
        UUID(as_uuid=True), ForeignKey("contribution_plans.id", ondelete="RESTRICT"), nullable=False
    )
    number = Column(Integer, nullable=False)
    starts_at = Column(DateTime(timezone=True), nullable=False)
    ends_at = Column(DateTime(timezone=True), nullable=False)
    status = Column(String(24), nullable=False, default="scheduled", index=True)
    completed_at = Column(DateTime(timezone=True), nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=_now)
    __table_args__ = (
        UniqueConstraint("circle_id", "number", name="uq_contribution_cycle_circle_number"),
    )


class ContributionObligation(Base):
    __tablename__ = "contribution_obligations"
    id = Column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    circle_id = Column(
        UUID(as_uuid=True),
        ForeignKey("circles.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    cycle_id = Column(
        UUID(as_uuid=True),
        ForeignKey("contribution_cycles.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    membership_id = Column(
        UUID(as_uuid=True),
        ForeignKey("circle_memberships.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    amount_minor = Column(BigInteger, nullable=False)
    currency = Column(String(3), nullable=False)
    due_at = Column(DateTime(timezone=True), nullable=False, index=True)
    grace_until = Column(DateTime(timezone=True), nullable=False, index=True)
    status = Column(String(24), nullable=False, default="scheduled", index=True)
    paid_at = Column(DateTime(timezone=True), nullable=True)
    late_at = Column(DateTime(timezone=True), nullable=True)
    missed_at = Column(DateTime(timezone=True), nullable=True)
    recovered_at = Column(DateTime(timezone=True), nullable=True)
    payment_intent_id = Column(
        UUID(as_uuid=True),
        ForeignKey("payment_intents.id", ondelete="RESTRICT"),
        nullable=True,
        unique=True,
    )
    created_at = Column(DateTime(timezone=True), nullable=False, default=_now)
    updated_at = Column(DateTime(timezone=True), nullable=False, default=_now, onupdate=_now)
    __table_args__ = (
        UniqueConstraint(
            "cycle_id", "membership_id", name="uq_contribution_obligation_cycle_member"
        ),
        CheckConstraint("amount_minor > 0", name="ck_contribution_obligations_amount_positive"),
        CheckConstraint(
            "upper(currency) = currency", name="ck_contribution_obligations_currency_uppercase"
        ),
        Index("ix_contribution_obligations_status_deadline", "status", "due_at", "grace_until"),
    )


class ContributionPaymentAllocation(Base):
    __tablename__ = "contribution_payment_allocations"
    id = Column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    obligation_id = Column(
        UUID(as_uuid=True),
        ForeignKey("contribution_obligations.id", ondelete="RESTRICT"),
        nullable=False,
        unique=True,
    )
    payment_intent_id = Column(
        UUID(as_uuid=True),
        ForeignKey("payment_intents.id", ondelete="RESTRICT"),
        nullable=False,
        unique=True,
    )
    amount_minor = Column(BigInteger, nullable=False)
    created_at = Column(DateTime(timezone=True), nullable=False, default=_now)
    __table_args__ = (
        CheckConstraint("amount_minor > 0", name="ck_contribution_allocations_amount_positive"),
    )


class PayoutObligation(Base):
    __tablename__ = "payout_obligations"
    id = Column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    circle_id = Column(
        UUID(as_uuid=True),
        ForeignKey("circles.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    cycle_id = Column(
        UUID(as_uuid=True),
        ForeignKey("contribution_cycles.id", ondelete="RESTRICT"),
        nullable=False,
        unique=True,
    )
    membership_id = Column(
        UUID(as_uuid=True),
        ForeignKey("circle_memberships.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    payout_position = Column(Integer, nullable=False)
    gross_amount_minor = Column(BigInteger, nullable=False)
    net_amount_minor = Column(BigInteger, nullable=False)
    currency = Column(String(3), nullable=False)
    status = Column(String(24), nullable=False, default="scheduled", index=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=_now)
    eligible_at = Column(DateTime(timezone=True), nullable=True)
    initiated_at = Column(DateTime(timezone=True), nullable=True)
    completed_at = Column(DateTime(timezone=True), nullable=True)
    __table_args__ = (
        UniqueConstraint(
            "circle_id", "payout_position", name="uq_payout_obligation_circle_position"
        ),
        CheckConstraint("gross_amount_minor > 0", name="ck_payout_obligations_gross_positive"),
        CheckConstraint("net_amount_minor > 0", name="ck_payout_obligations_net_positive"),
    )


class PayoutFundingAllocation(Base):
    """One required contributor-to-recipient transfer funding a payout.

    Full-funding semantics: the payout is COMPLETED only when every required
    allocation is confirmed with its wallet transaction reference. Each
    allocation is idempotent on (payout_obligation_id, contribution_obligation_id);
    a retry never re-transfers a succeeded allocation.
    """

    __tablename__ = "payout_funding_allocations"
    id = Column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    payout_obligation_id = Column(
        UUID(as_uuid=True),
        ForeignKey("payout_obligations.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    cycle_id = Column(
        UUID(as_uuid=True),
        ForeignKey("contribution_cycles.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    contribution_obligation_id = Column(
        UUID(as_uuid=True),
        ForeignKey("contribution_obligations.id", ondelete="RESTRICT"),
        nullable=False,
    )
    contributor_membership_id = Column(
        UUID(as_uuid=True),
        ForeignKey("circle_memberships.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    recipient_membership_id = Column(
        UUID(as_uuid=True),
        ForeignKey("circle_memberships.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    expected_amount_minor = Column(BigInteger, nullable=False)
    transferred_amount_minor = Column(BigInteger, nullable=False, default=0)
    wallet_transaction_id = Column(
        UUID(as_uuid=True), ForeignKey("transactions.id", ondelete="SET NULL"), nullable=True
    )
    status = Column(String(24), nullable=False, default="pending", index=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=_now)
    transferred_at = Column(DateTime(timezone=True), nullable=True)
    updated_at = Column(DateTime(timezone=True), nullable=False, default=_now, onupdate=_now)
    __table_args__ = (
        UniqueConstraint(
            "payout_obligation_id",
            "contribution_obligation_id",
            name="uq_payout_allocation_payout_obligation",
        ),
        CheckConstraint(
            "expected_amount_minor > 0", name="ck_payout_allocations_expected_positive"
        ),
        CheckConstraint(
            "transferred_amount_minor >= 0", name="ck_payout_allocations_transferred_nonnegative"
        ),
    )


class ContributionPenalty(Base):
    """Immutable penalty record attached to an obligation.

    A penalty is distinct from the contribution amount and never mutates the
    base obligation. Once applied it may only be adjusted through a durable
    waiver that records reason, actor, timestamps and the waived/remaining
    amounts (penalty immutability).
    """

    __tablename__ = "contribution_penalties"
    id = Column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    circle_id = Column(
        UUID(as_uuid=True),
        ForeignKey("circles.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    obligation_id = Column(
        UUID(as_uuid=True),
        ForeignKey("contribution_obligations.id", ondelete="RESTRICT"),
        nullable=False,
    )
    membership_id = Column(
        UUID(as_uuid=True),
        ForeignKey("circle_memberships.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    penalty_type = Column(String(24), nullable=False)
    amount_minor = Column(BigInteger, nullable=False)
    status = Column(String(24), nullable=False, default="applied", index=True)
    reason = Column(Text, nullable=True)
    applied_at = Column(DateTime(timezone=True), nullable=False, default=_now)
    waived_at = Column(DateTime(timezone=True), nullable=True)
    waived_by = Column(UUID(as_uuid=True), nullable=True)
    waived_amount_minor = Column(BigInteger, nullable=False, default=0)
    remaining_amount_minor = Column(BigInteger, nullable=False)
    __table_args__ = (
        UniqueConstraint(
            "obligation_id", "penalty_type", name="uq_contribution_penalty_obligation_type"
        ),
        CheckConstraint("amount_minor >= 0", name="ck_contribution_penalties_amount_nonnegative"),
        CheckConstraint(
            "remaining_amount_minor >= 0", name="ck_contribution_penalties_remaining_nonnegative"
        ),
        CheckConstraint(
            "waived_amount_minor >= 0", name="ck_contribution_penalties_waived_nonnegative"
        ),
    )


class ProcessedContributionEvent(Base):
    __tablename__ = "processed_contribution_events"
    event_id = Column(String(64), primary_key=True)
    event_type = Column(String(120), nullable=False)
    processed_at = Column(DateTime(timezone=True), nullable=False, default=_now)


class ContributionAudit(Base):
    __tablename__ = "contribution_audits"
    id = Column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    circle_id = Column(
        UUID(as_uuid=True),
        ForeignKey("circles.id", ondelete="RESTRICT"),
        nullable=False,
        index=True,
    )
    obligation_id = Column(
        UUID(as_uuid=True),
        ForeignKey("contribution_obligations.id", ondelete="RESTRICT"),
        nullable=True,
        index=True,
    )
    action = Column(String(100), nullable=False)
    reason = Column(Text, nullable=True)
    created_at = Column(DateTime(timezone=True), nullable=False, default=_now)
