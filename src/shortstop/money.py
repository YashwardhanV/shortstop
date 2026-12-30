"""Money is whole paise, held in an int. ₹480.00 is 48000."""

from decimal import Decimal


def rupees_to_paise(rupees: Decimal) -> int:
    if not isinstance(rupees, Decimal):
        raise TypeError(f"expected a Decimal, not a {type(rupees).__name__}")
    paise = rupees * 100
    if paise != int(paise):
        raise ValueError(f"₹{rupees} is not a whole number of paise")
    return int(paise)
