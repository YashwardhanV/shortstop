"""Draws a record as a picture, because banks want files and not database rows."""

from io import BytesIO

from PIL import Image, ImageDraw, ImageFont

from oppslab.models import ProofRecord
from oppslab.rulebook import IST
from oppslab.tools import RecordRow
from shortstop.money import in_rupees

WIDTH, MARGIN, LINE = 700, 30, 34

TITLES = {
    "customer": "Customer details",
    "delivery": "Delivery record",
    "chat": "Message",
    "policy": "Shop policy",
    "refund": "Refund record",
    "bank": "Bank entry",
    "authorisation": "Login and payment record",
    "invoice": "Invoice",
    "payment_receipt": "Payment receipt",
}

# The built-in font has only plain letters. These signs have a plain spelling.
SPELLED = str.maketrans(
    {
        "₹": "Rs. ",
        "“": '"',
        "”": '"',
        "‘": "'",
        "’": "'",
        "–": "-",
        "—": "-",
        "…": "...",
        "\xa0": " ",
    }
)


class CannotDrawError(Exception):
    """The picture would have unreadable characters in it."""


def draw(record: RecordRow | ProofRecord) -> bytes:
    """A PNG of the record. The same record always gives the same bytes."""
    at = record.happened_at.astimezone(IST)
    lines = [f"Record: {record.id}", f"Date: {at:%d %B %Y, %H:%M} (India)"]
    for name, value in record.details.items():
        label = name.removesuffix("_paise").replace("_", " ").capitalize()
        paise = name.endswith("_paise")
        shown = in_rupees(value) if paise else str(value)
        lines += wrap(f"{label}: {shown}".translate(SPELLED))
    title = TITLES[record.kind]
    for text in (title, *lines):
        # The built-in font has no Hindi, for example, and would draw empty boxes.
        if not text.isascii():
            raise CannotDrawError(f"{record.id} has characters that can't be drawn")

    height = 2 * MARGIN + 60 + LINE * len(lines)
    image = Image.new("L", (WIDTH, height), 255)
    pen = ImageDraw.Draw(image)
    pen.text((MARGIN, MARGIN), title, fill=0, font=ImageFont.load_default(30))
    for number, line in enumerate(lines):
        place = (MARGIN, MARGIN + 60 + number * LINE)
        pen.text(place, line, fill=0, font=ImageFont.load_default(20))
    out = BytesIO()
    image.save(out, "PNG", optimize=True)
    return out.getvalue()


def wrap(text: str, longest: int = 58) -> list[str]:
    lines = [""]
    for word in " ".join(text.split()).split(" "):
        if len(lines[-1]) + len(word) >= longest:
            lines.append("   ")
        lines[-1] = f"{lines[-1]} {word}" if lines[-1].strip() else lines[-1] + word
    return lines
