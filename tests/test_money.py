from decimal import Decimal

import pytest

from shortstop.money import rupees_to_paise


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
