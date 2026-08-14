"""Unit tests: validators, exceptions and pure helpers (no DB)."""

from decimal import Decimal

import pytest

from app.circles.exceptions import BadRequestException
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


def test_validate_circle_name_ok():
    assert validate_circle_name("  Ajo Circle  ") == "Ajo Circle"


def test_validate_circle_name_too_short():
    with pytest.raises(BadRequestException):
        validate_circle_name("a")


def test_validate_circle_name_too_long():
    with pytest.raises(BadRequestException):
        validate_circle_name("x" * 81)


def test_validate_circle_type_ok():
    assert validate_circle_type("private") == "private"


def test_validate_circle_type_bad():
    with pytest.raises(BadRequestException):
        validate_circle_type("secret")


def test_validate_min_members_too_high():
    with pytest.raises(BadRequestException):
        validate_min_members(101)


def test_validate_contribution_amount_ok():
    assert validate_contribution_amount(5000.0) == Decimal("5000.0")


def test_validate_contribution_amount_accepts_str_and_decimal():
    assert validate_contribution_amount("4500.75") == Decimal("4500.75")
    assert validate_contribution_amount(Decimal("4500.75")) == Decimal("4500.75")


def test_validate_contribution_amount_never_rounds_float_silently():
    # A float like 1000.1+2000.2 carries binary noise; str() captures it
    # exactly (deterministic) rather than silently rounding to a different
    # value. The API accepts Decimal/string inputs, so this only matters for
    # legacy float callers.
    amount = validate_contribution_amount(1000.1 + 2000.2)
    assert isinstance(amount, Decimal)
    assert amount == Decimal(str(1000.1 + 2000.2))


def test_validate_contribution_amount_too_low():
    with pytest.raises(BadRequestException):
        validate_contribution_amount(0.5)


def test_validate_contribution_amount_too_high():
    with pytest.raises(BadRequestException):
        validate_contribution_amount(2_000_000)


def test_validate_contribution_amount_non_numeric():
    with pytest.raises(BadRequestException):
        validate_contribution_amount("abc")


def test_validate_min_members_ok():
    assert validate_min_members(5) == 5


def test_validate_min_members_too_low():
    with pytest.raises(BadRequestException):
        validate_min_members(1)


def test_validate_min_members_not_int():
    with pytest.raises(BadRequestException):
        validate_min_members(3.5)


def test_validate_max_members_ok():
    assert validate_max_members(10) == 10


def test_validate_max_members_not_int():
    with pytest.raises(BadRequestException):
        validate_max_members("ten")


def test_validate_max_members_too_high():
    with pytest.raises(BadRequestException):
        validate_max_members(501)


def test_validate_max_members_crosses_min():
    with pytest.raises(BadRequestException):
        validate_max_members(4, min_members=5)


def test_validate_max_members_below_lowest_min():
    with pytest.raises(BadRequestException):
        validate_max_members(1)


def test_validate_frequency_ok():
    assert validate_frequency("monthly") == "monthly"


def test_validate_frequency_bad():
    with pytest.raises(BadRequestException):
        validate_frequency("yearly")


def test_validate_payout_order_ok():
    assert validate_payout_order("entry_order") == "entry_order"


def test_validate_payout_order_bad():
    with pytest.raises(BadRequestException):
        validate_payout_order("randomized")


def test_validate_trust_minimum_default():
    assert validate_trust_minimum(None) == 0


def test_validate_trust_minimum_ok():
    assert validate_trust_minimum(3) == 3


def test_validate_trust_minimum_too_high():
    with pytest.raises(BadRequestException):
        validate_trust_minimum(9)


def test_validate_trust_minimum_not_int():
    with pytest.raises(BadRequestException):
        validate_trust_minimum(2.5)


def test_validate_trust_minimum_negative():
    with pytest.raises(BadRequestException):
        validate_trust_minimum(-1)


def test_validate_invitation_code_uppercases():
    assert validate_invitation_code("  ab12CD34 ") == "AB12CD34"


def test_validate_invitation_code_empty():
    with pytest.raises(BadRequestException):
        validate_invitation_code("   ")


def test_validate_invitation_code_invalid_chars():
    with pytest.raises(BadRequestException):
        validate_invitation_code("AB-12-C")


# ---------------------------------------------------------------- exceptions


def test_all_circle_exceptions_constructible():
    """Every domain exception must be constructible with stable codes.

    Some are currently unused by the service but are part of the public API
    surface (the router/other modules may raise them later).
    """
    from app.circles import exceptions as exc

    cases = {
        exc.CircleNotFound: (),
        exc.MembershipNotFound: (),
        exc.InvitationNotFound: (),
        exc.JoinRequestNotFound: (),
        exc.DuplicateMembership: (),
        exc.DuplicateJoinRequest: (),
        exc.DuplicateInvitation: (),
        exc.CircleCapacityReached: (),
        exc.InvitationExpired: (),
        exc.InvitationCodeInactive: (),
        exc.OrganizerCannotJoinOwnCircle: (),
        exc.IllegalCircleTransition: ("draft", "completed"),
        exc.IllegalMembershipTransition: ("pending", "completed"),
        exc.CircleNotInState: ("Circle is closed",),
        exc.CircleAlreadyActive: (),
        exc.CircleNotActive: (),
        exc.CircleNotFormed: (),
        exc.RulesNotAccepted: (),
        exc.ExitNotAllowed: ("Member is locked in",),
        exc.ExitAlreadyRequested: (),
        exc.ExitRequestNotFound: (),
        exc.FormationIncomplete: (),
        exc.NotOrganizer: (),
        exc.NotAMember: (),
        exc.NotActiveMember: (),
        exc.NotCircleParticipant: (),
        exc.CircleEditingLocked: (),
    }
    seen = set()
    for cls, args in cases.items():
        inst = cls(*args)
        assert isinstance(inst.code, str) and inst.code
        seen.add(cls.__name__)
    assert seen == {cls.__name__ for cls in cases}
