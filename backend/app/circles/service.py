"""Circle service: all business rules, transactions, events and audit.

Transaction contract: functions stage rows + outbox events on the request
session and raise circles exceptions on failure. The request-scoped
get_session dependency commits (or rolls back) once at the end, so a failed
operation never leaves partial writes.

Invariant: circles publishes lifecycle events (app.circles.events) and stores a
full audit trail (CircleAudit) on every state change; it never reacts to
external events. Trust scoring is out of scope here.
"""

import secrets
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.models import User
from app.circles import events as circle_events
from app.circles import repository as repo
from app.circles.constants import (
    CIRCLE_STATUS_ACTIVE,
    CIRCLE_STATUS_ARCHIVED,
    CIRCLE_STATUS_CANCELLED,
    CIRCLE_STATUS_COMPLETED,
    CIRCLE_STATUS_DRAFT,
    CIRCLE_STATUS_FORMING,
    CIRCLE_STATUS_READY,
    CIRCLE_TRANSITIONS,
    DEFAULT_CURRENCY,
    DEFAULT_MAX_MEMBERS,
    DEFAULT_MIN_MEMBERS,
    FREQUENCY_DELTAS,
    INVITATION_CODE_ALPHABET,
    INVITATION_CODE_LENGTH,
    INVITATION_CODE_MAX_ATTEMPTS,
    INVITATION_CODE_TTL_DAYS,
    INVITATION_ACTIVE,
    INVITATION_USED,
    JOIN_REQUEST_APPROVED,
    JOIN_REQUEST_WAITLISTED,
    MEMBERSHIP_ACTIVE,
    MEMBERSHIP_APPROVED,
    MEMBERSHIP_COMPLETED,
    MEMBERSHIP_INVITED,
    MEMBERSHIP_LEFT,
    MEMBERSHIP_PENDING,
    MEMBERSHIP_REJECTED,
    MEMBERSHIP_REMOVED,
    MEMBERSHIP_REQUESTED,
    MEMBERSHIP_ROLE_MEMBER,
    MEMBERSHIP_ROLE_ORGANIZER,
)
from app.circles.exceptions import (
    BadRequestException as CirclesBadRequest,
)
from app.circles.exceptions import (
    CircleCapacityReached,
    CircleEditingLocked,
    CircleNotFormed,
    CircleNotInState,
    DuplicateInvitation,
    DuplicateJoinRequest,
    DuplicateMembership,
    ExitAlreadyRequested,
    ExitNotAllowed,
    IllegalCircleTransition,
    InvitationCodeInactive,
    InvitationExpired,
    InvitationNotFound,
    JoinRequestNotFound,
    MembershipNotFound,
    NotAMember,
    NotOrganizer,
    OrganizerCannotJoinOwnCircle,
    RulesNotAccepted,
)
from app.circles.models import (
    Circle,
    CircleInvitation,
    CircleJoinRequest,
    CircleMembership,
    CircleRules,
    CircleSettings,
    ContributionSchedule,
)
from app.circles.schemas import (
    CircleCreateRequest,
    CircleEditRequest,
    ExitRequestCreate,
    InvitationGenerateRequest,
    JoinDecisionRequest,
    JoinRequestCreate,
    RulesAcceptRequest,
)
from app.circles.validators import (
    validate_circle_name,
    validate_circle_type,
    validate_contribution_amount,
    validate_frequency,
    validate_invitation_code,
    validate_max_members,
    validate_min_members,
    validate_payout_order,
    validate_trust_minimum,
)

_utcnow = lambda: datetime.now(timezone.utc)  # noqa: E731


# ------------------------------------------------------------------ helpers


def _transition(circle: Circle, target: str) -> None:
    allowed = CIRCLE_TRANSITIONS.get(circle.status, set())
    if target not in allowed:
        raise IllegalCircleTransition(circle.status, target)
    circle.status = target


def _require_status(circle: Circle, status: str) -> None:
    if circle.status != status:
        raise CircleNotInState(f"Circle must be '{status}' but is '{circle.status}'")


def _require_organizer(actor: User, circle: Circle) -> None:
    if circle.organizer_id != actor.id:
        raise NotOrganizer()


async def _unique_code(db: AsyncSession) -> str:
    for _ in range(INVITATION_CODE_MAX_ATTEMPTS):
        code = "".join(
            secrets.choice(INVITATION_CODE_ALPHABET) for _ in range(INVITATION_CODE_LENGTH)
        )
        if await repo.get_invitation_by_code(db, code) is None:
            return code
    raise CirclesBadRequest("Could not allocate a unique invitation code; please retry")


# ==================================================================== lifetime


async def create_circle(db: AsyncSession, organizer: User, request: CircleCreateRequest) -> Circle:
    """Validate + persist a fresh circle in draft state.

    The organizer is its first member (pending until activation) and owns the
    organizer role; a settings row and ruleset v1 are created along with it.
    """
    name = validate_circle_name(request.name)
    circle_type = validate_circle_type(request.circle_type)
    amount = validate_contribution_amount(request.contribution_amount)
    frequency = validate_frequency(request.frequency)
    payout_order = validate_payout_order(request.payout_order)
    min_members = validate_min_members(request.min_members or DEFAULT_MIN_MEMBERS)
    max_members = validate_max_members(
        request.max_members or DEFAULT_MAX_MEMBERS, min_members=min_members
    )
    trust_minimum = validate_trust_minimum(request.trust_minimum or 0)
    currency = (request.currency or DEFAULT_CURRENCY).upper()

    circle = Circle(
        name=name,
        description=request.description,
        type=circle_type,
        status=CIRCLE_STATUS_DRAFT,
        organizer_id=organizer.id,
        currency=currency,
        contribution_amount=amount,
        frequency=frequency,
        min_members=min_members,
        max_members=max_members,
        payout_order=payout_order,
        trust_minimum=trust_minimum,
    )
    db.add(circle)
    await db.flush()

    settings = CircleSettings(circle_id=circle.id)
    db.add(settings)

    rules = CircleRules(
        circle_id=circle.id,
        version=1,
        contribution_amount=amount,
        frequency=frequency,
        payout_order=payout_order,
        payout_after_cycles=1,
        auto_withdraw=False,
        created_by=organizer.id,
    )
    db.add(rules)
    circle.rules_version = 1
    circle.settings = settings.id
    await db.flush()

    membership = CircleMembership(
        circle_id=circle.id,
        user_id=organizer.id,
        role=MEMBERSHIP_ROLE_ORGANIZER,
        status=MEMBERSHIP_PENDING,
    )
    db.add(membership)
    await db.flush()

    correlation = str(uuid4())
    await repo.record_audit(
        db,
        circle_id=circle.id,
        actor_user_id=organizer.id,
        action=circle_events.EVENT_CIRCLE_CREATED,
        entity_type="circle",
        entity_id=circle.id,
        reason="Circle created",
        correlation_id=correlation,
    )
    await repo.create_activity(
        db,
        circle_id=circle.id,
        actor_user_id=organizer.id,
        activity_type="circle.created",
        message=f"Circle '{name}' was created",
    )
    await circle_events.publish_circle_event(
        db,
        circle_events.EVENT_CIRCLE_CREATED,
        user_id=organizer.id,
        actor=str(organizer.id),
        reason="Circle created",
        correlation_id=correlation,
        payload={"circle_id": str(circle.id), "type": circle_type},
    )
    return circle


async def edit_circle(
    db: AsyncSession, actor: User, circle: Circle, request: CircleEditRequest
) -> Circle:
    """Edit a draft circle's mutable attributes (locked once forming begins)."""
    if circle.status != CIRCLE_STATUS_DRAFT:
        raise CircleEditingLocked()

    if request.name is not None:
        circle.name = request.name
    if request.description is not None:
        circle.description = request.description
    if request.max_members is not None:
        circle.max_members = validate_max_members(
            request.max_members, min_members=circle.min_members
        )
    if request.contribution_amount is not None:
        circle.contribution_amount = validate_contribution_amount(request.contribution_amount)
    await db.flush()

    await circle_events.publish_circle_event(
        db,
        circle_events.EVENT_CIRCLE_EDITED,
        user_id=actor.id,
        actor=str(actor.id),
        reason="Circle draft edited",
        payload={"circle_id": str(circle.id)},
    )
    await repo.record_audit(
        db,
        circle_id=circle.id,
        actor_user_id=actor.id,
        action=circle_events.EVENT_CIRCLE_EDITED,
        entity_type="circle",
        entity_id=circle.id,
        reason="Draft edited",
    )
    return circle


async def start_forming(db: AsyncSession, actor: User, circle: Circle) -> Circle:
    """Draft -> forming opens the door to join requests and invitation codes."""
    _require_organizer(actor, circle)
    _transition(circle, CIRCLE_STATUS_FORMING)
    await repo.record_audit(
        db,
        circle_id=circle.id,
        actor_user_id=actor.id,
        action="circle.status",
        entity_type="circle",
        entity_id=circle.id,
        reason="Started forming",
    )
    return circle


async def mark_ready(db: AsyncSession, actor: User, circle: Circle) -> Circle:
    """Forming -> ready once the minimum membership quota is met."""
    _require_organizer(actor, circle)
    _require_status(circle, CIRCLE_STATUS_FORMING)
    count = await repo.count_occupied_slots(db, circle.id)
    if count < circle.min_members:
        raise CircleNotFormed(
            f"Need at least {circle.min_members} members to form; currently {count}"
        )
    _transition(circle, CIRCLE_STATUS_READY)
    await repo.record_audit(
        db,
        circle_id=circle.id,
        actor_user_id=actor.id,
        action="circle.status",
        entity_type="circle",
        entity_id=circle.id,
        reason="marked ready",
    )
    return circle


async def activate_circle(db: AsyncSession, actor: User, circle: Circle) -> Circle:
    """Ready -> active. Promotes pending memberships and seeds cycle-1 schedule."""
    _require_organizer(actor, circle)
    _require_status(circle, CIRCLE_STATUS_READY)

    pending = await repo.get_contributing_memberships(db, circle.id)
    if circle.min_members and len(pending) < circle.min_members:
        raise CircleNotFormed(
            f"Need at least {circle.min_members} contributing members to activate"
        )

    _transition(circle, CIRCLE_STATUS_ACTIVE)
    circle.started_at = _utcnow()
    for member in pending:
        if member.status in (MEMBERSHIP_PENDING, MEMBERSHIP_APPROVED, MEMBERSHIP_INVITED):
            member.status = MEMBERSHIP_ACTIVE
            member.joined_at = member.joined_at or _utcnow()

    await _seed_schedule_cycle(db, circle, cycle=1)
    await db.flush()

    await repo.record_audit(
        db,
        circle_id=circle.id,
        actor_user_id=actor.id,
        action=circle_events.EVENT_CIRCLE_ACTIVATED,
        entity_type="circle",
        entity_id=circle.id,
        reason="Circle activated",
    )
    await repo.create_activity(
        db,
        circle_id=circle.id,
        actor_user_id=actor.id,
        activity_type="circle.activated",
        message="Circle is now active",
    )
    await circle_events.publish_circle_event(
        db,
        circle_events.EVENT_CIRCLE_ACTIVATED,
        user_id=actor.id,
        actor=str(actor.id),
        reason="Circle activated",
        payload={"circle_id": str(circle.id)},
    )
    return circle


async def _seed_schedule_cycle(
    db: AsyncSession, circle: Circle, cycle: int
) -> list[ContributionSchedule]:
    """Create contribution schedule rows for every contributing member."""
    members = await repo.get_contributing_memberships(db, circle.id)
    delta = FREQUENCY_DELTAS.get(circle.frequency, timedelta(days=30))
    base = circle.started_at or _utcnow()
    rows: list[ContributionSchedule] = []
    for member in members:
        existing = await repo.get_member_schedule(db, member.id, cycle)
        if existing:
            continue
        rows.append(
            ContributionSchedule(
                circle_id=circle.id,
                membership_id=member.id,
                cycle=cycle,
                due_date=base + timedelta(days=delta.days * (cycle - 1)),
                amount=circle.contribution_amount,
            )
        )
    db.add_all(rows)
    await db.flush()
    return rows


async def complete_circle(
    db: AsyncSession, actor: User, circle: Circle, reason: str | None = None
) -> Circle:
    """Active -> completed. Finalizes every membership."""
    _require_organizer(actor, circle)
    _require_status(circle, CIRCLE_STATUS_ACTIVE)
    memberships = await repo.get_contributing_memberships(db, circle.id)
    for member in memberships:
        member.status = repo.finalize_membership_status(member)

    circle.completed_at = _utcnow()
    _transition(circle, CIRCLE_STATUS_COMPLETED)
    await db.flush()

    await repo.record_audit(
        db,
        circle_id=circle.id,
        actor_user_id=actor.id,
        action=circle_events.EVENT_CIRCLE_COMPLETED,
        entity_type="circle",
        entity_id=circle.id,
        reason=reason,
    )
    await repo.create_activity(
        db,
        circle_id=circle.id,
        actor_user_id=actor.id,
        activity_type="circle.completed",
        message="Circle completed",
    )
    await circle_events.publish_circle_event(
        db,
        circle_events.EVENT_CIRCLE_COMPLETED,
        user_id=actor.id,
        actor=str(actor.id),
        reason=reason or "Circle completed",
        payload={"circle_id": str(circle.id)},
    )
    return circle


async def archive_circle(db: AsyncSession, actor: User, circle: Circle) -> Circle:
    """Completed/cancelled -> archived."""
    _require_organizer(actor, circle)
    if circle.status not in (CIRCLE_STATUS_COMPLETED, CIRCLE_STATUS_CANCELLED):
        raise CircleNotInState("Only completed or cancelled circles can be archived")
    _transition(circle, CIRCLE_STATUS_ARCHIVED)
    await repo.record_audit(
        db,
        circle_id=circle.id,
        actor_user_id=actor.id,
        action=circle_events.EVENT_CIRCLE_ARCHIVED,
        entity_type="circle",
        entity_id=circle.id,
        reason="Circle archived",
    )
    await circle_events.publish_circle_event(
        db,
        circle_events.EVENT_CIRCLE_ARCHIVED,
        user_id=actor.id,
        actor=str(actor.id),
        payload={"circle_id": str(circle.id)},
    )
    return circle


async def cancel_circle(
    db: AsyncSession, actor: User, circle: Circle, reason: str | None = None
) -> Circle:
    """Cancel a pre-activation circle; frees every membership slot."""
    _require_organizer(actor, circle)
    if circle.status not in (CIRCLE_STATUS_DRAFT, CIRCLE_STATUS_FORMING, CIRCLE_STATUS_READY):
        raise CircleNotInState("Only pre-activation circles can be cancelled")
    _transition(circle, CIRCLE_STATUS_CANCELLED)
    memberships = await repo.get_memberships(db, circle.id)
    for member in memberships:
        if member.status not in (MEMBERSHIP_LEFT, MEMBERSHIP_REMOVED):
            member.status = MEMBERSHIP_REMOVED
    await db.flush()

    await repo.record_audit(
        db,
        circle_id=circle.id,
        actor_user_id=actor.id,
        action=circle_events.EVENT_CIRCLE_CANCELLED,
        entity_type="circle",
        entity_id=circle.id,
        reason=reason,
    )
    await circle_events.publish_circle_event(
        db,
        circle_events.EVENT_CIRCLE_CANCELLED,
        user_id=actor.id,
        actor=str(actor.id),
        reason=reason or "Circle cancelled",
        payload={"circle_id": str(circle.id)},
    )
    return circle


# =================================================================== invitations


async def generate_invitation(
    db: AsyncSession,
    actor: User,
    circle: Circle,
    request: InvitationGenerateRequest,
) -> CircleInvitation:
    """Organizer mints an invite code for a private circle."""
    _require_organizer(actor, circle)
    if circle.status not in (CIRCLE_STATUS_DRAFT, CIRCLE_STATUS_FORMING):
        raise CircleEditingLocked("Invitations can only be generated while forming")

    email = (request.invitee_email or "").strip().lower() or None
    if email:
        existing = await repo.get_pending_invitation_for_circle(db, circle.id)
        if existing and existing.invitee_email == email:
            raise DuplicateInvitation()

    code = await _unique_code(db)
    invitation = CircleInvitation(
        circle_id=circle.id,
        inviter_id=actor.id,
        invitee_email=email,
        code=code,
        status=INVITATION_ACTIVE,
        expires_at=_utcnow() + timedelta(days=INVITATION_CODE_TTL_DAYS),
    )
    db.add(invitation)
    if circle.status == CIRCLE_STATUS_DRAFT:
        circle.status = CIRCLE_STATUS_FORMING
    await db.flush()

    await repo.record_audit(
        db,
        circle_id=circle.id,
        actor_user_id=actor.id,
        action=circle_events.EVENT_INVITATION_GENERATED,
        entity_type="invitation",
        entity_id=invitation.id,
        reason="Invitation generated",
    )
    await repo.create_activity(
        db,
        circle_id=circle.id,
        actor_user_id=actor.id,
        activity_type="invitation.generated",
        message="A new invitation code was generated",
    )
    await circle_events.publish_circle_event(
        db,
        circle_events.EVENT_INVITATION_GENERATED,
        user_id=actor.id,
        actor=str(actor.id),
        reason="Invitation generated",
        payload={"circle_id": str(circle.id), "code": code},
    )
    return invitation


async def redeem_invitation(
    db: AsyncSession, user: User, code: str
) -> tuple[CircleInvitation, CircleMembership]:
    """Apply a private-circle invite code, creating a requested membership.

    Private circle invite -> join request -> organizer reviews -> approve /
    reject / waitlist -> applicant accepts rules -> pending -> active at
    formation.
    """
    code = validate_invitation_code(code)
    invitation = await repo.get_invitation_by_code(db, code)
    if invitation is None:
        raise InvitationNotFound(f"Invitation code '{code}' not found")

    circle = await repo.get_circle(db, invitation.circle_id)
    if circle is None:
        raise InvitationNotFound("Invitation's circle no longer exists")
    if circle.status in (
        CIRCLE_STATUS_ACTIVE,
        CIRCLE_STATUS_COMPLETED,
        CIRCLE_STATUS_CANCELLED,
        CIRCLE_STATUS_ARCHIVED,
    ):
        raise InvitationCodeInactive("This circle is no longer accepting members")
    if invitation.status != INVITATION_ACTIVE:
        raise InvitationCodeInactive("This invitation code is not active")
    if invitation.expires_at and invitation.expires_at < _utcnow():
        invitation.status = "expired"
        await db.flush()
        raise InvitationExpired("This invitation code has expired")
    # user.email is optional (phone-first accounts); an email-bound invite can
    # only be redeemed by a user who actually has that email.
    if invitation.invitee_email and (user.email or "").lower() != invitation.invitee_email:
        raise InvitationNotFound("Invitation was not issued to this email")

    if circle.organizer_id == user.id:
        raise OrganizerCannotJoinOwnCircle()

    existing = await repo.get_membership(db, circle.id, user.id)
    if existing and existing.status not in ("left", "removed", "rejected"):
        raise DuplicateMembership()
    if await repo.get_open_join_request(db, circle.id, user.id):
        raise DuplicateJoinRequest()
    if await repo.count_occupied_slots(db, circle.id) >= circle.max_members:
        raise CircleCapacityReached()

    membership = CircleMembership(
        circle_id=circle.id,
        user_id=user.id,
        role=MEMBERSHIP_ROLE_MEMBER,
        status=MEMBERSHIP_REQUESTED,
    )
    db.add(membership)
    invitation.status = INVITATION_USED
    invitation.redeemed_at = _utcnow()
    invitation.invitee_user_id = user.id
    await db.flush()

    join_request = CircleJoinRequest(
        circle_id=circle.id,
        user_id=user.id,
        status="requested",
    )
    db.add(join_request)
    await db.flush()

    correlation = str(uuid4())
    await repo.record_audit(
        db,
        circle_id=circle.id,
        actor_user_id=user.id,
        action=circle_events.EVENT_JOIN_REQUESTED,
        entity_type="join_request",
        entity_id=join_request.id,
        reason="Applied with invite code",
        correlation_id=correlation,
    )
    await circle_events.publish_circle_event(
        db,
        circle_events.EVENT_JOIN_REQUESTED,
        user_id=user.id,
        actor=str(user.id),
        reason="Applied with invite code",
        correlation_id=correlation,
        payload={"circle_id": str(circle.id), "code": code},
    )
    return invitation, membership


async def request_join(
    db: AsyncSession, user: User, circle: Circle, request: JoinRequestCreate
) -> CircleJoinRequest:
    """Join via public or private discovery (no code required)."""
    if circle.type != "public":
        raise CirclesBadRequest("Only public circles accept direct join requests")
    if circle.status not in (
        CIRCLE_STATUS_DRAFT,
        CIRCLE_STATUS_FORMING,
        CIRCLE_STATUS_READY,
    ):
        raise CircleNotInState("Circle is no longer accepting join requests")
    if circle.organizer_id == user.id:
        raise OrganizerCannotJoinOwnCircle()
    if await repo.get_open_join_request(db, circle.id, user.id):
        raise DuplicateJoinRequest()
    if await repo.count_occupied_slots(db, circle.id) >= circle.max_members:
        raise CircleCapacityReached()

    join_request = CircleJoinRequest(
        circle_id=circle.id,
        user_id=user.id,
        status="requested",
        message=request.message,
    )
    db.add(join_request)
    await db.flush()
    await circle_events.publish_circle_event(
        db,
        circle_events.EVENT_JOIN_REQUESTED,
        user_id=user.id,
        actor=str(user.id),
        payload={"circle_id": str(circle.id)},
    )
    return join_request


async def decide_join_request(
    db: AsyncSession,
    organizer: User,
    join_request: CircleJoinRequest,
    decision: JoinDecisionRequest,
) -> CircleJoinRequest:
    """Approve / reject / waitlist a pending join request."""
    circle = await repo.get_circle(db, join_request.circle_id)
    if circle is None:
        raise JoinRequestNotFound()
    _require_organizer(organizer, circle)
    if join_request.status not in ("requested", JOIN_REQUEST_WAITLISTED):
        raise CirclesBadRequest("Join request is no longer pending")
    if join_request.status == JOIN_REQUEST_APPROVED:
        raise CirclesBadRequest("Join request was already approved")

    if decision.decision == "approve":
        membership = await repo.get_membership(db, circle.id, join_request.user_id)
        exclude_id = membership.id if membership is not None else None
        capacity = await repo.count_occupied_slots(db, circle.id, exclude_membership_id=exclude_id)
        if capacity >= circle.max_members:
            join_request.status = JOIN_REQUEST_WAITLISTED
            await db.flush()
            await circle_events.publish_circle_event(
                db, circle_events.EVENT_JOIN_WAITLISTED, user_id=join_request.user_id
            )
            return join_request

        join_request.status = JOIN_REQUEST_APPROVED
        join_request.decided_by = organizer.id
        join_request.decided_at = _utcnow()
        if membership is None:
            membership = CircleMembership(
                circle_id=circle.id,
                user_id=join_request.user_id,
                role=MEMBERSHIP_ROLE_MEMBER,
                status=MEMBERSHIP_APPROVED,
            )
            db.add(membership)
        elif membership.status in (MEMBERSHIP_REQUESTED, MEMBERSHIP_APPROVED, MEMBERSHIP_INVITED):
            membership.status = MEMBERSHIP_APPROVED
        await db.flush()

        await repo.record_audit(
            db,
            circle_id=circle.id,
            actor_user_id=organizer.id,
            action=circle_events.EVENT_JOIN_APPROVED,
            entity_type="join_request",
            entity_id=join_request.id,
            reason=decision.reason,
        )
        await circle_events.publish_circle_event(
            db,
            circle_events.EVENT_JOIN_APPROVED,
            user_id=join_request.user_id,
            actor=str(organizer.id),
            payload={"circle_id": str(circle.id)},
        )
        return join_request

    if decision.decision == "waitlist":
        join_request.status = JOIN_REQUEST_WAITLISTED
        join_request.decided_by = organizer.id
        join_request.decided_at = _utcnow()
        await db.flush()
        await circle_events.publish_circle_event(
            db,
            circle_events.EVENT_JOIN_WAITLISTED,
            user_id=join_request.user_id,
            actor=str(organizer.id),
            payload={"circle_id": str(circle.id)},
        )
        return join_request

    if decision.decision == "reject":
        join_request.status = "rejected"
        join_request.decided_by = organizer.id
        join_request.decided_at = _utcnow()
        membership = await repo.get_membership(db, circle.id, join_request.user_id)
        if membership is not None and membership.status in (
            MEMBERSHIP_REQUESTED,
            MEMBERSHIP_APPROVED,
            MEMBERSHIP_INVITED,
        ):
            membership.status = MEMBERSHIP_REJECTED
        await db.flush()

        await repo.record_audit(
            db,
            circle_id=circle.id,
            actor_user_id=organizer.id,
            action=circle_events.EVENT_JOIN_REJECTED,
            entity_type="join_request",
            entity_id=join_request.id,
            reason=decision.reason,
        )
        await circle_events.publish_circle_event(
            db,
            circle_events.EVENT_JOIN_REJECTED,
            user_id=join_request.user_id,
            actor=str(organizer.id),
            payload={"circle_id": str(circle.id)},
        )
        return join_request

    raise CirclesBadRequest(f"Unknown decision: {decision.decision}")


async def accept_rules(
    db: AsyncSession, actor: User, circle: Circle, request: RulesAcceptRequest
) -> CircleMembership:
    """Applicant accepts the rules -> membership becomes pending (acquiring)."""
    membership = await repo.get_membership(db, circle.id, actor.id)
    if membership is None:
        raise NotAMember("You must join the circle first")
    if membership.status not in (MEMBERSHIP_APPROVED, MEMBERSHIP_INVITED):
        raise CirclesBadRequest("Rules can only be accepted once your application is approved")
    if not request.accept:
        raise RulesNotAccepted()

    rules = await repo.get_rules(db, circle.id, version=circle.rules_version)
    if rules is None:
        raise CirclesBadRequest("Circle rules missing; cannot accept")

    membership.status = MEMBERSHIP_PENDING
    membership.joined_at = membership.joined_at or _utcnow()
    await db.flush()

    await repo.record_audit(
        db,
        circle_id=circle.id,
        actor_user_id=actor.id,
        action=circle_events.EVENT_MEMBER_JOINED,
        entity_type="membership",
        entity_id=membership.id,
        reason="Applicant accepted rules",
    )
    await circle_events.publish_circle_event(
        db,
        circle_events.EVENT_MEMBER_JOINED,
        user_id=actor.id,
        actor=str(actor.id),
        reason="Applicant accepted rules",
        payload={"circle_id": str(circle.id), "rules_version": rules.version},
    )
    return membership


# ==================================================================== membership


async def _mark_terminated(
    db: AsyncSession,
    circle: Circle,
    membership: CircleMembership,
    *,
    reason: str,
    action: str,
    target_status: str = MEMBERSHIP_REMOVED,
) -> None:
    repo.mark_membership_terminated(membership, reason=reason, status=target_status)
    await repo.record_audit(
        db,
        circle_id=circle.id,
        actor_user_id=membership.user_id,
        action=action,
        entity_type="membership",
        entity_id=membership.id,
        reason=reason,
    )


async def request_exit(
    db: AsyncSession, user: User, circle: Circle, request: ExitRequestCreate
) -> CircleMembership:
    """Exit policy by lifecycle stage.

    Forming (draft):    free leave.
    Ready/funding:      member requests exit; organizer approves + replacement.
    Active:             member requests "review"; auto-approval never; members
                        who already received a payout must stay until finish.
    """
    membership = await repo.get_membership(db, circle.id, user.id)
    if membership is None or membership.status in (
        MEMBERSHIP_LEFT,
        MEMBERSHIP_REMOVED,
        MEMBERSHIP_REJECTED,
        MEMBERSHIP_COMPLETED,
    ):
        raise NotAMember("You are not an acquiring member of this circle")

    if circle.status in (CIRCLE_STATUS_DRAFT, CIRCLE_STATUS_FORMING):
        await _mark_terminated(
            db,
            circle,
            membership,
            reason=request.reason or "draft leave",
            action="exit.approved",
            target_status=MEMBERSHIP_LEFT,
        )
        await circle_events.publish_circle_event(
            db,
            circle_events.EVENT_EXIT_APPROVED,
            user_id=user.id,
            reason=request.reason or "draft leave",
            payload={"circle_id": str(circle.id)},
        )
        return membership

    if circle.status in (CIRCLE_STATUS_READY, CIRCLE_STATUS_ACTIVE):
        if membership.status not in (MEMBERSHIP_PENDING, MEMBERSHIP_ACTIVE):
            raise NotAMember("Only acquiring members can request an exit")
        if circle.status == CIRCLE_STATUS_ACTIVE and membership.payout_received_count >= 1:
            raise ExitNotAllowed(
                "You already received a payout and must finish the cycle before exiting"
            )
        open_review = await repo.get_open_exit_review(db, circle.id, membership.id)
        if open_review:
            raise ExitAlreadyRequested()
        await repo.record_audit(
            db,
            circle_id=circle.id,
            actor_user_id=user.id,
            action="exit.requested",
            entity_type="membership",
            entity_id=membership.id,
            reason=request.reason or "exit requested",
        )
        await circle_events.publish_circle_event(
            db,
            circle_events.EVENT_EXIT_REQUESTED,
            user_id=user.id,
            reason=request.reason,
            payload={"circle_id": str(circle.id)},
        )
        return membership

    raise ExitNotAllowed("Exit is not allowed in the current circle state")


async def decide_exit(
    db: AsyncSession,
    organizer: User,
    circle: Circle,
    member_user_id: UUID,
    request: str,
) -> CircleMembership:
    """Organizer approves/rejects an exit for preparing review submission."""
    _require_organizer(organizer, circle)
    membership = await repo.get_membership(db, circle.id, member_user_id)
    if membership is None:
        raise MembershipNotFound("Target user is not a member")
    if membership.status not in (MEMBERSHIP_PENDING, MEMBERSHIP_ACTIVE):
        raise ExitNotAllowed("Only acquiring members can be exited")

    approve = request == "approve"
    if circle.status == CIRCLE_STATUS_ACTIVE and membership.payout_received_count >= 1 and approve:
        raise ExitNotAllowed("Member already received a payout; exit cannot be approved")

    if approve:
        await _mark_terminated(
            db,
            circle,
            membership,
            reason="exit approved",
            action="exit.approved",
            target_status=MEMBERSHIP_LEFT,
        )
        await circle_events.publish_circle_event(
            db,
            circle_events.EVENT_EXIT_APPROVED,
            user_id=member_user_id,
            actor=str(organizer.id),
            payload={"circle_id": str(circle.id)},
        )
    else:
        await repo.record_audit(
            db,
            circle_id=circle.id,
            actor_user_id=organizer.id,
            action="exit.rejected",
            entity_type="membership",
            entity_id=membership.id,
            reason="exit rejected by organizer",
        )
        await circle_events.publish_circle_event(
            db,
            circle_events.EVENT_EXIT_REJECTED,
            user_id=member_user_id,
            actor=str(organizer.id),
            payload={"circle_id": str(circle.id)},
        )
    return membership


async def remove_member(
    db: AsyncSession, organizer: User, circle: Circle, member_user_id: UUID
) -> CircleMembership:
    """Organizer removes a member during formation (free, no exit review)."""
    _require_organizer(organizer, circle)
    if member_user_id == organizer.id:
        raise CirclesBadRequest("Organizer cannot remove themself")
    if circle.status not in (CIRCLE_STATUS_DRAFT, CIRCLE_STATUS_FORMING, CIRCLE_STATUS_READY):
        raise CircleEditingLocked("Members can only be removed during formation")
    membership = await repo.get_membership(db, circle.id, member_user_id)
    if membership is None:
        raise MembershipNotFound()
    await _mark_terminated(db, circle, membership, reason="removed", action="member.removed")
    await circle_events.publish_circle_event(
        db,
        circle_events.EVENT_MEMBER_REMOVED,
        user_id=member_user_id,
        actor=str(organizer.id),
        reason="Member removed",
        payload={"circle_id": str(circle.id)},
    )
    return membership


async def mark_membership_payout_received(
    db: AsyncSession, circle: Circle, membership: CircleMembership, amount: Decimal
) -> CircleMembership:
    """Book payout receipt (payment engine integration point)."""
    if membership.circle_id != circle.id:  # pragma: no cover - defensive
        raise MembershipNotFound()
    membership.payout_received_count += 1
    await repo.record_audit(
        db,
        circle_id=circle.id,
        actor_user_id=None,
        action="payout.received",
        entity_type="membership",
        entity_id=membership.id,
        reason=f"payout scheduled (amount={amount})",
    )
    return membership


async def mark_membership_contributed(
    db: AsyncSession, circle_id: UUID, membership: CircleMembership
) -> CircleMembership:
    """Book one contributed cycle when a contribution payment confirms."""
    membership.contributed_cycles += 1
    await repo.record_audit(
        db,
        circle_id=circle_id,
        actor_user_id=None,
        action="contribution.paid",
        entity_type="membership",
        entity_id=membership.id,
        reason="contributor funded their contribution",
    )
    return membership


async def complete_circle_automatically(db: AsyncSession, circle: Circle) -> Circle:
    """Active -> completed, driven by the Contribution Engine at the final cycle.

    Same finalization as complete_circle but system-actored: no organizer
    request is required because completion is an ordinary outcome of all
    contribution cycles concluding, not an operator decision.
    """
    if circle.status != CIRCLE_STATUS_ACTIVE:
        return circle
    memberships = await repo.get_contributing_memberships(db, circle.id)
    for member in memberships:
        member.status = repo.finalize_membership_status(member)

    circle.completed_at = _utcnow()
    _transition(circle, CIRCLE_STATUS_COMPLETED)
    await db.flush()

    await repo.record_audit(
        db,
        circle_id=circle.id,
        actor_user_id=None,
        action=circle_events.EVENT_CIRCLE_COMPLETED,
        entity_type="circle",
        entity_id=circle.id,
        reason="All contribution cycles completed",
    )
    await repo.create_activity(
        db,
        circle_id=circle.id,
        actor_user_id=None,
        activity_type="circle.completed",
        message="Circle completed",
    )
    await circle_events.publish_circle_event(
        db,
        circle_events.EVENT_CIRCLE_COMPLETED,
        user_id=circle.organizer_id,
        actor="system",
        reason="All contribution cycles completed",
        payload={"circle_id": str(circle.id)},
    )
    return circle
