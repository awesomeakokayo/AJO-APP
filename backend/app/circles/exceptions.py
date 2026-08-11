"""Circles domain exceptions.

Domain-specific subclasses of the shared AppException so API clients keep
receiving the same HTTP error shape (status + detail) with a stable `code`
that the circles API can document.
"""

from app.core.exceptions import (
    BadRequestException,
    ConflictException,
    ForbiddenException,
    NotFoundException,
)

# ---------------------------------------------------------------- not found


class CircleNotFound(NotFoundException):
    def __init__(self, detail: str = "Circle not found"):
        super().__init__(detail=detail)
        self.code = "circle_not_found"


class MembershipNotFound(NotFoundException):
    def __init__(self, detail: str = "Circle membership not found"):
        super().__init__(detail=detail)
        self.code = "circle_membership_not_found"


class InvitationNotFound(NotFoundException):
    def __init__(self, detail: str = "Circle invitation not found"):
        super().__init__(detail=detail)
        self.code = "circle_invitation_not_found"


class JoinRequestNotFound(NotFoundException):
    def __init__(self, detail: str = "Circle join request not found"):
        super().__init__(detail=detail)
        self.code = "circle_join_request_not_found"


# ---------------------------------------------------------------- conflicts


class DuplicateMembership(ConflictException):
    def __init__(self, detail: str = "User is already a member of this circle"):
        super().__init__(detail=detail)
        self.code = "duplicate_membership"


class DuplicateJoinRequest(ConflictException):
    def __init__(self, detail: str = "A join request already exists for this circle"):
        super().__init__(detail=detail)
        self.code = "duplicate_join_request"


class DuplicateInvitation(ConflictException):
    def __init__(self, detail: str = "A pending invitation already exists for this user"):
        super().__init__(detail=detail)
        self.code = "duplicate_invitation"


class CircleCapacityReached(ConflictException):
    def __init__(self, detail: str = "Circle has reached its maximum capacity"):
        super().__init__(detail=detail)
        self.code = "circle_capacity_reached"


class InvitationExpired(ConflictException):
    def __init__(self, detail: str = "Invitation code has expired"):
        super().__init__(detail=detail)
        self.code = "invitation_expired"


class InvitationCodeInactive(ConflictException):
    def __init__(self, detail: str = "Invitation code is not active"):
        super().__init__(detail=detail)
        self.code = "invitation_inactive"


class OrganizerCannotJoinOwnCircle(ConflictException):
    def __init__(self, detail: str = "The circle organizer cannot join their own circle"):
        super().__init__(detail=detail)
        self.code = "organizer_cannot_join_own_circle"


# ---------------------------------------------------------------- bad request


class IllegalCircleTransition(BadRequestException):
    def __init__(self, current: str, target: str):
        super().__init__(detail=f"Illegal circle transition: {current} -> {target}")
        self.code = "illegal_circle_transition"


class IllegalMembershipTransition(BadRequestException):
    def __init__(self, current: str, target: str):
        super().__init__(detail=f"Illegal membership transition: {current} -> {target}")
        self.code = "illegal_membership_transition"


class CircleNotInState(BadRequestException):
    def __init__(self, detail: str = "Circle is not in the required state"):
        super().__init__(detail=detail)
        self.code = "circle_not_in_state"


class CircleAlreadyActive(BadRequestException):
    def __init__(self, detail: str = "Circle is already active"):
        super().__init__(detail=detail)
        self.code = "circle_already_active"


class CircleNotActive(BadRequestException):
    def __init__(self, detail: str = "Circle is not active"):
        super().__init__(detail=detail)
        self.code = "circle_not_active"


class CircleNotFormed(BadRequestException):
    def __init__(self, detail: str = "Circle has not met its formation requirements"):
        super().__init__(detail=detail)
        self.code = "circle_not_formed"


class RulesNotAccepted(BadRequestException):
    def __init__(self, detail: str = "Circle rules must be accepted before proceeding"):
        super().__init__(detail=detail)
        self.code = "rules_not_accepted"


class ExitNotAllowed(BadRequestException):
    def __init__(self, detail: str = "Exit is not allowed in the current state"):
        super().__init__(detail=detail)
        self.code = "exit_not_allowed"


class ExitAlreadyRequested(ConflictException):
    def __init__(self, detail: str = "An exit request already exists for this member"):
        super().__init__(detail=detail)
        self.code = "exit_already_requested"


class ExitRequestNotFound(NotFoundException):
    def __init__(self, detail: str = "Exit request not found"):
        super().__init__(detail=detail)
        self.code = "exit_request_not_found"


class FormationIncomplete(BadRequestException):
    def __init__(self, detail: str = "Formation is incomplete"):
        super().__init__(detail=detail)
        self.code = "formation_incomplete"


# ---------------------------------------------------------------- permissions


class NotOrganizer(ForbiddenException):
    def __init__(self, detail: str = "Only the circle organizer can perform this action"):
        super().__init__(detail=detail)
        self.code = "not_organizer"


class NotAMember(ForbiddenException):
    def __init__(self, detail: str = "You are not a member of this circle"):
        super().__init__(detail=detail)
        self.code = "not_a_member"


class NotActiveMember(ForbiddenException):
    def __init__(self, detail: str = "Your membership is not active"):
        super().__init__(detail=detail)
        self.code = "membership_not_active"


class NotCircleParticipant(ForbiddenException):
    def __init__(self, detail: str = "You are not part of this circle"):
        super().__init__(detail=detail)
        self.code = "not_circle_participant"


class CircleEditingLocked(ForbiddenException):
    def __init__(self, detail: str = "Circle can no longer be edited after activation"):
        super().__init__(detail=detail)
        self.code = "circle_editing_locked"
