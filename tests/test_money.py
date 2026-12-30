from decimal import Decimal

import pytest

from shortstop.money import paise_to_rupees, rupees_to_paise


@pytest.mark.parametrize(
    ("rupees", "paise"),
    [("480.00", 48000), ("85.5", 8550), ("0.01", 1), ("1000", 100000)],
)
def test_converts_rupees_to_whole_paise(rupees: str, paise: int) -> None:
    result = rupees_to_paise(Decimal(rupees))

    assert result == paise
    assert type(result) is int


def test_refuses_an_amount_smaller_than_one_paisa() -> None:
    with pytest.raises(ValueError, match="whole number of paise"):
        rupees_to_paise(Decimal("10.005"))


def test_refuses_a_float() -> None:
    with pytest.raises(TypeError, match="float"):
        rupees_to_paise(0.1)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    ("paise", "rupees"),
    [(48000, "480.00"), (5, "0.05"), (0, "0.00"), (-32360, "-323.60"), (-5, "-0.05")],
)
def test_writes_paise_as_rupees(paise: int, rupees: str) -> None:
    assert paise_to_rupees(paise) == rupees
