"""
Tests for #28: the base Calculation class cannot be created, only its types (Addition,
Subtraction, Multiplication, Division). A bare Calculation would be saved with
type "calculation", which is not a CalculationType: the API then failed with 500 on that
user's whole history list, and on reading or editing the row. Nothing created one, but
a new feature could, so it is refused where it would start.
"""
import pytest

from app.models.calculation import (Addition, Calculation, Division, Modulus,
                                    Multiplication, Power, Subtraction)
from app.schemas.calculation import CalculationType

TYPES = [Addition, Subtraction, Multiplication, Division, Power, Modulus]


def test_base_calculation_cannot_be_created(db_session, test_user):
    with pytest.raises(TypeError, match=r"Calculation\.create"):
        Calculation(user_id=test_user.id, inputs=[1, 2])
    assert db_session.query(Calculation).filter_by(user_id=test_user.id).count() == 0


@pytest.mark.parametrize("calc_class", TYPES, ids=lambda c: c.__name__)
def test_each_type_can_still_be_created_and_saved(db_session, test_user, calc_class):
    calc = calc_class(user_id=test_user.id, inputs=[6, 3])
    db_session.add(calc)
    db_session.commit()
    assert db_session.get(Calculation, calc.id).type == calc.type


def test_factory_refuses_the_base_type_name(test_user):
    with pytest.raises(ValueError, match="Unsupported calculation type"):
        Calculation.create("calculation", test_user.id, [1, 2])


def test_every_saved_type_is_a_calculation_type():
    """The types that can be stored are exactly the ones the API accepts and returns."""
    stored = {mapper.polymorphic_identity
              for mapper in Calculation.__mapper__.self_and_descendants
              if mapper.class_ is not Calculation}
    assert stored == {member.value for member in CalculationType}
