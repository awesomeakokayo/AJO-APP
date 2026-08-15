import uuid
from datetime import datetime, timezone

from sqlalchemy import (
    CheckConstraint,
    Column,
    DateTime,
    Float,
    Enum,
    ForeignKey,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import relationship

from app.db.base import Base


class User(Base):
    __tablename__ = "users"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    full_name = Column(String(255), nullable=False)
    phone = Column(String(20), unique=True, nullable=False, index=True)
    # Optional: phone-first registration means an account can exist without an
    # email. It is added later from Settings and verified via OTP. The unique
    # index stays; Postgres permits multiple NULLs.
    email = Column(String(255), unique=True, nullable=True, index=True)
    phone_verified_at = Column(DateTime(timezone=True), nullable=True)
    email_verified_at = Column(DateTime(timezone=True), nullable=True)
    status = Column(
        Enum(
            "pending_verification",
            "active",
            "suspended",
            "banned",
            "deactivated",
            name="user_status",
        ),
        nullable=False,
        default="pending_verification",
    )
    failed_login_attempts = Column(Integer, nullable=False, default=0)
    locked_until = Column(DateTime(timezone=True), nullable=True)
    # Overall risk score (0-1, higher == riskier). Mirrored from the Risk
    # Engine (app.risk); other contexts gate on it cheaply. Read-only here.
    risk_score = Column(Float, nullable=False, default=0.0, server_default="0.0")
    created_at = Column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
    )
    updated_at = Column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )

    credentials = relationship("Credential", back_populates="user", cascade="all, delete-orphan")
    devices = relationship("Device", back_populates="user", cascade="all, delete-orphan")
    refresh_tokens = relationship(
        "RefreshToken", back_populates="user", cascade="all, delete-orphan"
    )
    verifications = relationship(
        "Verification", back_populates="user", cascade="all, delete-orphan"
    )
    audit_logs = relationship("AuditLog", back_populates="user", cascade="all, delete-orphan")
    trust_profile = relationship(
        "TrustProfile", uselist=False, back_populates="user", cascade="all, delete-orphan"
    )

    __table_args__ = (
        CheckConstraint(
            "status IN ('pending_verification', 'active', 'suspended', 'banned', 'deactivated')",
            name="ck_user_status",
        ),
    )


class Credential(Base):
    __tablename__ = "credentials"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    credential_type = Column(Enum("password", "pin", name="credential_type"), nullable=False)
    hash = Column(Text, nullable=False)
    hash_algo_version = Column(Integer, nullable=False, default=1)
    updated_at = Column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )

    user = relationship("User", back_populates="credentials")

    __table_args__ = (
        UniqueConstraint("user_id", "credential_type", name="uq_user_credential_type"),
    )


class Device(Base):
    __tablename__ = "devices"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    device_fingerprint = Column(String(512), nullable=False)
    first_seen_at = Column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
    )
    last_seen_at = Column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
    )
    status = Column(
        Enum(
            "unrecognized",
            "pending_trust",
            "trusted",
            "revoked",
            name="device_status",
        ),
        nullable=False,
        default="unrecognized",
    )

    user = relationship("User", back_populates="devices")

    __table_args__ = (
        CheckConstraint(
            "status IN ('unrecognized', 'pending_trust', 'trusted', 'revoked')",
            name="ck_device_status",
        ),
    )


class RefreshToken(Base):
    __tablename__ = "refresh_tokens"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    device_id = Column(
        UUID(as_uuid=True), ForeignKey("devices.id", ondelete="SET NULL"), nullable=True
    )
    token_hash = Column(String(128), unique=True, nullable=False)
    family_id = Column(UUID(as_uuid=True), nullable=False, index=True)
    issued_at = Column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
    )
    expires_at = Column(DateTime(timezone=True), nullable=False)
    status = Column(
        Enum(
            "active",
            "rotated",
            "revoked",
            "expired",
            name="refresh_token_status",
        ),
        nullable=False,
        default="active",
    )
    replaced_by = Column(UUID(as_uuid=True), nullable=True)

    user = relationship("User", back_populates="refresh_tokens")

    __table_args__ = (
        CheckConstraint(
            "status IN ('active', 'rotated', 'revoked', 'expired')",
            name="ck_refresh_token_status",
        ),
    )


class Verification(Base):
    __tablename__ = "verifications"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    verification_type = Column(
        Enum(
            "phone",
            "email",
            "nin",
            "bvn",
            "face",
            "bank",
            "document",
            name="verification_type",
        ),
        nullable=False,
    )
    provider = Column(String(100), nullable=True)
    provider_reference = Column(String(255), nullable=True)
    status = Column(
        Enum(
            "not_started",
            "pending",
            "verified",
            "failed",
            "expired",
            name="verification_status",
        ),
        nullable=False,
        default="not_started",
    )
    verified_at = Column(DateTime(timezone=True), nullable=True)
    raw_response_ref = Column(String(255), nullable=True)
    created_at = Column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
    )

    user = relationship("User", back_populates="verifications")

    __table_args__ = (
        CheckConstraint(
            "status IN ('not_started', 'pending', 'verified', 'failed', 'expired')",
            name="ck_verification_status",
        ),
    )


class AuditLog(Base):
    __tablename__ = "audit_logs"

    id = Column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id = Column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True, index=True
    )
    action = Column(String(100), nullable=False, index=True)
    metadata_ = Column("metadata", Text, nullable=True)
    ip_address = Column(String(45), nullable=True)
    request_id = Column(String(100), nullable=True)
    created_at = Column(
        DateTime(timezone=True),
        nullable=False,
        default=lambda: datetime.now(timezone.utc),
    )

    user = relationship("User", back_populates="audit_logs")
