"""Pure validators for circles inputs.

Validation functions take primitives and raise circles exceptions; they do
no I/O and no state so they can be unit-tested in isolation and composed in
service functions.
"""

from decimal import Decimal, InvalidOperation

from app.circles.constants import (
    CIRCLE_NAME_MAX_LENGTH,
    CIRCLE_NAME_MIN_LENGTH,
    CIRCLE_TYPES,
    CONTRIBUTION_AMOUNT_MAX,
    CONTRIBUTION_AMOUNT_MIN,
    CONTRIBUTION_FREQUENCIES,
    MAX_MEMBERS_MAX,
    MAX_MEMBERS_MIN,
    MIN_MEMBERS_MAX,
    MIN_MEMBERS_MIN,
    PAYOUT_ORDERS,
    TRUST_MINIMUM_MAX,
    TRUST_MINIMUM_MIN,
)
from app.circles.exceptions import BadRequestException


def validate_circle_name(name: str) -> str:
    name = (name or "").strip()
    if len(name) < CIRCLE_NAME_MIN_LENGTH:
        raise BadRequestException(
            f"Circle name must be at least {CIRCLE_NAME_MIN_LENGTH} characters"
        )
    if len(name) > CIRCLE_NAME_MAX_LENGTH:
        raise BadRequestException(
            f"Circle name must be at most {CIRCLE_NAME_MAX_LENGTH} characters"
        )
    return name


def validate_circle_type(circle_type: str) -> str:
    if circle_type not in CIRCLE_TYPES:
        raise BadRequestException(f"circle_type must be one of: {', '.join(CIRCLE_TYPES)}")
    return circle_type


def validate_contribution_amount(amount) -> Decimal:
    """Validate a contribution amount as Decimal major units (no float drift).

    Accepts int/float/str/Decimal; the float path goes through str() so the
    value is captured exactly as the client supplied it, never binary-
    rounded, matching the Numeric(18,2) column semantics.
    """
    try:
        amount = Decimal(str(amount))
    except (TypeError, ValueError, InvalidOperation):
        raise BadRequestException("Contribution amount must be a number") from None
    if amount < Decimal(str(CONTRIBUTION_AMOUNT_MIN)):
        raise BadRequestException(f"Contribution amount must be at least {CONTRIBUTION_AMOUNT_MIN}")
    if amount > Decimal(str(CONTRIBUTION_AMOUNT_MAX)):
        raise BadRequestException(f"Contribution amount must be at most {CONTRIBUTION_AMOUNT_MAX}")
    return amount


def validate_min_members(value: int) -> int:
    if not isinstance(value, int) or isinstance(value, bool):
        raise BadRequestException("min_members must be an integer")
    if value < MIN_MEMBERS_MIN:
        raise BadRequestException(f"min_members must be at least {MIN_MEMBERS_MIN}")
    if value > MIN_MEMBERS_MAX:
        raise BadRequestException(f"min_members must be at most {MIN_MEMBERS_MAX}")
    return value


def validate_max_members(max_members: int, min_members: int | None = None) -> int:
    if not isinstance(max_members, int) or isinstance(max_members, bool):
        raise BadRequestException("max_members must be an integer")
    if max_members < MAX_MEMBERS_MIN:
        raise BadRequestException(f"max_members must be at least {MAX_MEMBERS_MIN}")
    if max_members > MAX_MEMBERS_MAX:
        raise BadRequestException(f"max_members must be at most {MAX_MEMBERS_MAX}")
    if min_members is not None and max_members < min_members:
        raise BadRequestException("max_members cannot be smaller than min_members")
    return max_members


def validate_frequency(frequency: str) -> str:
    if frequency not in CONTRIBUTION_FREQUENCIES:
        raise BadRequestException(
            f"frequency must be one of: {', '.join(CONTRIBUTION_FREQUENCIES)}"
        )
    return frequency


def validate_payout_order(order: str) -> str:
    if order not in PAYOUT_ORDERS:
        raise BadRequestException(f"payout_order must be one of: {', '.join(PAYOUT_ORDERS)}")
    return order


def validate_trust_minimum(value: int | None) -> int:
    if value is None:
        return 0
    if not isinstance(value, int) or isinstance(value, bool):
        raise BadRequestException("trust_minimum must be an integer")
    if value < TRUST_MINIMUM_MIN:
        raise BadRequestException(f"trust_minimum must be at least {TRUST_MINIMUM_MIN}")
    if value > TRUST_MINIMUM_MAX:
        raise BadRequestException(f"trust_minimum must be at most {TRUST_MINIMUM_MAX}")
    return value


def validate_invitation_code(code: str) -> str:
    code = (code or "").strip().upper()
    if not code:
        raise BadRequestException("Invitation code is required")
    if not code.isalnum() or not code.isascii():
        raise BadRequestException("Invitation code format is invalid")
    return code
