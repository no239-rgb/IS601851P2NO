"""
Unit tests for the Phase 8 operation types, Power and Modulus (app/models/calculation.py).
No database: the results are computed by the models themselves.
"""
import math
import uuid

import pytest

import app.models.user  # noqa: F401  (Calculation's relationship needs User mapped)
from app.models.calculation import Calculation, Modulus, Power


def result(calc_type, inputs):
    return Calculation.create(calc_type, uuid.uuid4(), inputs).get_result()


def test_factory_makes_the_new_types():
    assert isinstance(Calculation.create("power", uuid.uuid4(), [2, 3]), Power)
    assert isinstance(Calculation.create("MODULUS", uuid.uuid4(), [7, 2]), Modulus)


@pytest.mark.parametrize("inputs, expected", [
    ([2, 3], 8), ([2, 3, 2], 64), ([4, 0.5], 2), ([-2, 3], -8), ([-2, 2], 4),
    ([10, 0], 1), ([0, 0], 1), ([0, 5], 0), ([2, -1], 0.5), ([2, -1, -2], 4),
    ([9, 0.5, 2], 9), ([1.5, 2], 2.25), ([10, -400], 0),
])
def test_power(inputs, expected):
    assert result("power", inputs) == pytest.approx(expected)


@pytest.mark.parametrize("inputs, message", [
    ([0, -1], "Zero cannot be raised to a negative power."),
    ([0, 2, -1], "Zero cannot be raised to a negative power."),       # 0^2 = 0, then 0^-1
    ([-8, 1 / 3], "A negative number cannot be raised to a fractional power."),
    ([-2, 3, 0.5], "A negative number cannot be raised to a fractional power."),
    ([10, 400], "The result is too large to calculate."),
    ([2, 1e308], "The result is too large to calculate."),
    ([-10, 401], "The result is too large to calculate."),               # -inf
])
def test_power_refusals(inputs, message):
    with pytest.raises(ValueError, match=message):
        result("power", inputs)


def test_power_never_returns_a_complex_number():
    """Python's ** would: (-8) ** (1/3) is a complex number, not -2."""
    assert isinstance((-8) ** (1 / 3), complex)
    with pytest.raises(ValueError):
        result("power", [-8, 1 / 3])


@pytest.mark.parametrize("inputs, expected", [
    ([17, 5], 2), ([100, 7, 3], 2), ([7.5, 2], 1.5), ([10, 5], 0), ([3, 10], 3),
    ([0, 5], 0), ([-7, 3], -1), ([7, -3], 1), ([-7, -3], -1), ([1e308, 3], math.fmod(1e308, 3)),
])
def test_modulus(inputs, expected):
    assert result("modulus", inputs) == pytest.approx(expected)


def test_modulus_sign_follows_the_dividend_like_javascript():
    """JavaScript's % (the Edit preview) gives -7 % 3 = -1; Python's own % gives 2."""
    assert -7 % 3 == 2
    assert result("modulus", [-7, 3]) == -1


@pytest.mark.parametrize("inputs", [[5, 0], [5, -0.0], [10, 3, 0]])
def test_modulus_refuses_a_zero_divisor(inputs):
    with pytest.raises(ValueError, match="Cannot divide by zero."):
        result("modulus", inputs)


@pytest.mark.parametrize("calc_type", ["power", "modulus"])
def test_shared_input_rules(calc_type):
    with pytest.raises(ValueError, match="at least two numbers"):
        result(calc_type, [5])
    calc = Calculation.create(calc_type, uuid.uuid4(), [1, 2])
    calc.inputs = "1, 2"
    with pytest.raises(ValueError, match="must be a list"):
        calc.get_result()
