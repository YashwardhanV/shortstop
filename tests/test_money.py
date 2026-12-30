from decimal import Decimal

import pytest

from shortstop.money import in_rupees, paise_to_rupees, rupees_to_paise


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


@pytest.mark.parametrize(
    ("paise", "shown"),
    [
        (5, "₹0.05"),
        (99_900, "₹999.00"),
        (100_000, "₹1,000.00"),
        (12_345_678, "₹1,23,456.78"),
        (85_880_693, "₹8,58,806.93"),
        (1_234_567_800, "₹1,23,45,678.00"),
        (-32_360, "-₹323.60"),
    ],
)
def test_groups_rupees_the_indian_way(paise: int, shown: str) -> None:
    assert in_rupees(paise) == shown
