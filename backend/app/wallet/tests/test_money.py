"""Money conversion edge cases (minor-unit store, exact Decimal rounding)."""

from decimal import Decimal

import pytest

from app.wallet.constants import MAX_TRANSACTION_AMOUNT
from app.wallet.exceptions import AmountExceedsLimit, InvalidAmount
from app.wallet.money import format_amount_kobo, parse_amount_kobo


def test_parse_decimal_major_units_to_kobo():
    assert parse_amount_kobo(Decimal("5000.00")) == 500_000
    assert parse_amount_kobo(Decimal("0.01")) == 1
    assert parse_amount_kobo(Decimal("1000000")) == 100_000_000


def test_parse_int_token_amounts():
    assert parse_amount_kobo(5) == 500
    with pytest.raises(InvalidAmount):
        parse_amount_kobo(0)


def test_parse_string_amount():
    assert parse_amount_kobo("250.50") == 25_050


def test_parse_rejects_zero_and_negative():
    with pytest.raises(InvalidAmount):
        parse_amount_kobo(Decimal("0"))
    with pytest.raises(InvalidAmount):
        parse_amount_kobo(Decimal("-100"))
    with pytest.raises(InvalidAmount):
        parse_amount_kobo(0)


def test_parse_rejects_sub_kobo_precision():
    with pytest.raises(InvalidAmount):
        parse_amount_kobo(Decimal("0.001"))
    with pytest.raises(InvalidAmount):
        parse_amount_kobo(Decimal("1.235"))


def test_parse_rejects_non_numeric_and_float():
    with pytest.raises(InvalidAmount):
        parse_amount_kobo("not-money")
    with pytest.raises(InvalidAmount):
        parse_amount_kobo(10.5)
    with pytest.raises(InvalidAmount):
        parse_amount_kobo("NaN")
    with pytest.raises(InvalidAmount):
        parse_amount_kobo("Infinity")
    with pytest.raises(InvalidAmount):
        parse_amount_kobo(True)
    with pytest.raises(InvalidAmount):
        parse_amount_kobo([100])


def test_parse_rejects_overflow():
    with pytest.raises(AmountExceedsLimit):
        parse_amount_kobo(Decimal(MAX_TRANSACTION_AMOUNT // 100 + 1))


def test_parse_accepts_at_limit():
    assert parse_amount_kobo(Decimal(MAX_TRANSACTION_AMOUNT // 100)) == (
        (MAX_TRANSACTION_AMOUNT // 100) * 100
    )


def test_format_roundtrip():
    kobo = 1_234_567
    assert format_amount_kobo(kobo) == Decimal("12345.67")
    assert parse_amount_kobo(format_amount_kobo(kobo)) == kobo


def test_format_zero():
    assert format_amount_kobo(0) == Decimal("0.00")


def test_format_rejects_invalid():
    with pytest.raises(InvalidAmount):
        format_amount_kobo(-1)
    with pytest.raises(InvalidAmount):
        format_amount_kobo(1.5)
    with pytest.raises(InvalidAmount):
        format_amount_kobo("100")
