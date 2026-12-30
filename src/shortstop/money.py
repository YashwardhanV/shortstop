"""Money is whole paise, held in an int. ₹480.00 is 48000."""

from decimal import Decimal


def rupees_to_paise(rupees: Decimal) -> int:
    if not isinstance(rupees, Decimal):
        raise TypeError(f"expected a Decimal, not a {type(rupees).__name__}")
    paise = rupees * 100
    if paise != int(paise):
        raise ValueError(f"₹{rupees} is not a whole number of paise")
    return int(paise)


def paise_to_rupees(paise: int) -> str:
    sign = "-" if paise < 0 else ""
    return f"{sign}{abs(paise) // 100}.{abs(paise) % 100:02d}"


def in_rupees(paise: int) -> str:
    """For people to read, grouped the Indian way: ₹8,58,806.93."""
    whole, part = paise_to_rupees(abs(paise)).split(".")
    head, tail = whole[:-3], whole[-3:]
    groups: list[str] = []
    while head:
        groups.insert(0, head[-2:])
        head = head[:-2]
    sign = "-" if paise < 0 else ""
    return f"{sign}₹{','.join([*groups, tail])}.{part}"
