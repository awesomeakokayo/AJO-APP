"""Exact money conversion between Decimal (API boundary) and integer minor units.

The database stores integral minor units (kobo) everywhere; floats never
enter the wallet module. Conversions use Decimal arithmetic exclusively and
reject any input that would require rounding.
"""

from decimal import Context, Decimal, InvalidOperation, ROUND_HALF_UP

from app.wallet.constants import CURRENCY_EXPONENT, MAX_TRANSACTION_AMOUNT, MIN_TRANSACTION_AMOUNT
from app.wallet.exceptions import AmountExceedsLimit, InvalidAmount

_MINOR_UNITS_FACTOR = Decimal(10) ** CURRENCY_EXPONENT


def parse_amount_kobo(value: Decimal | int | str) -> int:
    """Convert a major-unit amount into integral minor units (kobo).

    Raises InvalidAmount for non-finite, non-numeric, zero, or negative
    amounts and for fractions smaller than one kobo; raises
    AmountExceedsLimit above the configured ceiling.
    """
    if isinstance(value, bool):
        raise InvalidAmount()
    if isinstance(value, int):
        amount = Decimal(value)
    elif isinstance(value, str):
        try:
            amount = Decimal(value)
        except InvalidOperation:
            raise InvalidAmount()
    elif isinstance(value, Decimal):
        amount = value
    else:
        raise InvalidAmount()

    if not amount.is_finite():
        raise InvalidAmount()

    scaled = amount * _MINOR_UNITS_FACTOR
    if scaled != scaled.to_integral_value():
        raise InvalidAmount()

    kobo = int(scaled)
    if kobo < MIN_TRANSACTION_AMOUNT:
        raise InvalidAmount()
    if kobo > MAX_TRANSACTION_AMOUNT:
        raise AmountExceedsLimit()
    return kobo


def format_amount_kobo(kobo: int) -> Decimal:
    """Format stored minor units as a Decimal in major units (money output)."""
    if not isinstance(kobo, int) or isinstance(kobo, bool) or kobo < 0:
        raise InvalidAmount()
    return (Decimal(kobo) / _MINOR_UNITS_FACTOR).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP, context=Context(prec=38)
    )
