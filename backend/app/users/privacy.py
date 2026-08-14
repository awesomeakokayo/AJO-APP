"""User privacy: notification preferences, data export, and account deletion."""

import json
import uuid
from datetime import datetime, timezone

from sqlalchemy import select, update

from app.auth.models import AuditLog, RefreshToken, User, Verification
from app.core.exceptions import BadRequestException, NotFoundException
from app.users.models import (
    Role,
    SecurityEvent,
    TrustProfile,
    UserPreference,
    UserRole,
)

_DEFAULTS = {
    "email_notifications": True,
    "sms_notifications": True,
    "push_notifications": True,
    "marketing_opt_in": False,
}


async def get_preferences(session, user_id: uuid.UUID) -> UserPreference:
    result = await session.execute(select(UserPreference).where(UserPreference.user_id == user_id))
    prefs = result.scalar_one_or_none()
    if prefs is None:
        return UserPreference(user_id=user_id, **_DEFAULTS)
    return prefs


async def update_preferences(
    session,
    user_id: uuid.UUID,
    *,
    email_notifications: bool | None = None,
    sms_notifications: bool | None = None,
    push_notifications: bool | None = None,
    marketing_opt_in: bool | None = None,
) -> UserPreference:
    prefs = await get_preferences(session, user_id)
    if not await session.get(User, user_id):
        raise NotFoundException("User not found")
    if not _is_persisted(prefs):
        session.add(prefs)
    if email_notifications is not None:
        prefs.email_notifications = email_notifications
    if sms_notifications is not None:
        prefs.sms_notifications = sms_notifications
    if push_notifications is not None:
        prefs.push_notifications = push_notifications
    if marketing_opt_in is not None:
        prefs.marketing_opt_in = marketing_opt_in
    prefs.updated_at = datetime.now(timezone.utc)
    await session.flush()
    return prefs


def _is_persisted(obj) -> bool:
    return bool(getattr(obj, "created_at", None))


async def export_user_data(session, user_id: uuid.UUID) -> dict:
    """Assemble the user's own data as a portable JSON document."""
    from app.contributions.repository import list_user_obligations
    from app.wallet.balances import wallet_balance
    from app.wallet.repository import get_wallets_for_user, list_wallet_transactions

    user = await session.get(User, user_id)
    if user is None:
        raise NotFoundException("User not found")

    trust = (
        await session.execute(select(TrustProfile).where(TrustProfile.user_id == user_id))
    ).scalar_one_or_none()

    verifications = list(
        (
            await session.execute(
                select(Verification).where(Verification.user_id == user_id)
            )
        ).scalars()
    )

    prefs = await get_preferences(session, user_id)

    roles = list(
        (
            await session.execute(
                select(Role.name)
                .join(UserRole, UserRole.role_id == Role.id)
                .where(UserRole.user_id == user_id)
                .order_by(Role.name)
            )
        ).scalars()
    )

    wallets = []
    for wallet in await get_wallets_for_user(session, user_id):
        balance = await wallet_balance(session, wallet.id)
        # No cap: a GDPR-style export must include the complete transaction
        # history, not the first 200 rows.
        transactions = await list_wallet_transactions(session, wallet.id, limit=None)
        wallets.append(
            {
                "currency": wallet.currency,
                "status": wallet.status,
                "ledger_balance": balance.ledger_balance,
                "held": balance.held,
                "available": balance.available,
                "transactions": [
                    {
                        "type": t.transaction_type,
                        "status": t.status,
                        "amount": t.amount,
                        "currency": t.currency,
                        "created_at": t.created_at.isoformat() if t.created_at else None,
                    }
                    for t in transactions
                ],
            }
        )

    obligations = [
        {
            "cycle": o.cycle_id and str(o.cycle_id),
            "amount": o.amount_minor,
            "currency": o.currency,
            "status": o.status,
            "paid_at": o.paid_at.isoformat() if o.paid_at else None,
        }
        for o in await list_user_obligations(session, user_id)
    ]

    # Circles the user organized, memberships, and payouts received — the
    # participation record previously omitted from the export.
    from app.circles.models import Circle, CircleMembership
    from app.contributions.models import PayoutObligation

    circles = [
        {
            "id": str(c.id),
            "name": c.name,
            "type": c.type,
            "status": c.status,
            "currency": c.currency,
            "contribution_amount": str(c.contribution_amount),
            "frequency": c.frequency,
            "started_at": c.started_at.isoformat() if c.started_at else None,
            "completed_at": c.completed_at.isoformat() if c.completed_at else None,
            "created_at": c.created_at.isoformat() if c.created_at else None,
        }
        for c in (
            await session.execute(
                select(Circle).where(Circle.organizer_id == user_id).order_by(Circle.created_at)
            )
        ).scalars()
    ]

    memberships = [
        {
            "circle_id": str(m.circle_id),
            "role": m.role,
            "status": m.status,
            "joined_at": m.joined_at.isoformat() if m.joined_at else None,
            "contributed_cycles": m.contributed_cycles,
            "payout_received_count": m.payout_received_count,
            "created_at": m.created_at.isoformat() if m.created_at else None,
        }
        for m in (
            await session.execute(
                select(CircleMembership)
                .where(CircleMembership.user_id == user_id)
                .order_by(CircleMembership.created_at)
            )
        ).scalars()
    ]

    payouts = [
        {
            "circle_id": str(p.circle_id),
            "cycle_id": str(p.cycle_id),
            "payout_position": p.payout_position,
            "status": p.status,
            "gross_amount_minor": p.gross_amount_minor,
            "net_amount_minor": p.net_amount_minor,
            "eligible_at": p.eligible_at.isoformat() if p.eligible_at else None,
            "initiated_at": p.initiated_at.isoformat() if p.initiated_at else None,
            "completed_at": p.completed_at.isoformat() if p.completed_at else None,
        }
        for p in (
            await session.execute(
                select(PayoutObligation)
                .join(CircleMembership, PayoutObligation.membership_id == CircleMembership.id)
                .where(CircleMembership.user_id == user_id)
                .order_by(PayoutObligation.created_at)
            )
        ).scalars()
    ]

    return {
        "exported_at": datetime.now(timezone.utc).isoformat(),
        "profile": {
            "full_name": user.full_name,
            "phone": user.phone,
            "email": user.email,
            "status": user.status,
            "created_at": user.created_at.isoformat() if user.created_at else None,
        },
        "trust": (
            {
                "identity_confidence": trust.identity_confidence,
                "contribution_reliability": trust.contribution_reliability,
                "community_rating": trust.community_rating,
                "organizer_rating": trust.organizer_rating,
                "financial_stability": trust.financial_stability,
                "overall_trust_index": trust.overall_trust_index,
                "trust_level": trust.trust_level,
            }
            if trust is not None
            else None
        ),
        "verifications": [
            {
                "type": v.verification_type,
                "status": v.status,
                "verified_at": v.verified_at.isoformat() if v.verified_at else None,
            }
            for v in verifications
        ],
        "preferences": {
            "email_notifications": prefs.email_notifications,
            "sms_notifications": prefs.sms_notifications,
            "push_notifications": prefs.push_notifications,
            "marketing_opt_in": prefs.marketing_opt_in,
        },
        "roles": roles,
        "wallets": wallets,
        "contribution_obligations": obligations,
        "circles": circles,
        "memberships": memberships,
        "payouts": payouts,
    }


async def request_account_deletion(session, user_id: uuid.UUID) -> None:
    """Soft-delete: deactivate the account, revoke sessions, refuse when
    funds would be stranded in the wallet."""
    from app.wallet.balances import held_balance, wallet_balance
    from app.wallet.repository import get_wallets_for_user

    user = await session.get(User, user_id)
    if user is None:
        raise NotFoundException("User not found")

    for wallet in await get_wallets_for_user(session, user_id):
        balance = await wallet_balance(session, wallet.id)
        held = await held_balance(session, wallet.id)
        if balance.ledger_balance != 0 or held != 0:
            raise BadRequestException(
                "Withdraw or settle all wallet funds before closing your account"
            )

    # A member with open obligations in an active circle cannot deactivate:
    # their future contributions fund other members' payouts, and a deactivated
    # account would strand the circle (polish finding on account deletion).
    from sqlalchemy import func

    from app.circles.constants import CIRCLE_STATUS_ACTIVE
    from app.circles.models import Circle, CircleMembership
    from app.contributions.constants import OBLIGATION_PAID
    from app.contributions.models import ContributionObligation

    open_obligations = (
        await session.execute(
            select(func.count())
            .select_from(ContributionObligation)
            .join(CircleMembership, ContributionObligation.membership_id == CircleMembership.id)
            .join(Circle, CircleMembership.circle_id == Circle.id)
            .where(
                CircleMembership.user_id == user_id,
                Circle.status == CIRCLE_STATUS_ACTIVE,
                ContributionObligation.status != OBLIGATION_PAID,
            )
        )
    ).scalar()
    if open_obligations:
        raise BadRequestException(
            "Settle your outstanding contributions in active circles before closing your account"
        )

    user.status = "deactivated"
    user.updated_at = datetime.now(timezone.utc)

    await session.execute(
        update(RefreshToken)
        .where(RefreshToken.user_id == user_id, RefreshToken.status == "active")
        .values(status="revoked")
    )

    session.add(
        AuditLog(
            user_id=user_id,
            action="user.account_deletion_requested",
            metadata_=json.dumps({"requested_at": datetime.now(timezone.utc).isoformat()}),
        )
    )
    session.add(
        SecurityEvent(
            user_id=user_id,
            event_type="account_deletion_requested",
            triggered_step_up="pending",
        )
    )
    await session.flush()