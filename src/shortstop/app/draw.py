"""The bars and the look of the screens.

This is the only place that writes HTML. It gets kinds and amounts and never a text
from a record, because those are only ever shown as code.
"""

from collections.abc import Iterable, Sequence
from html import escape

import streamlit as st

from shortstop.app.worklist import ARRIVED, Piece
from shortstop.causes import Cause
from shortstop.money import in_rupees

HATCHED = "repeating-linear-gradient(135deg, #171c26 0 6px, #2c3546 6px 12px)"
INK = "#0b0e13"

# What each piece is called, its colour, and a text colour that can be read on it.
# What arrived is a quiet slate, so that the eye goes to what is missing. The others
# are muted on purpose, because this is a tool for money. They were checked for
# colour-blind people on the dark background, in this order. Amber is for what can't
# be undone, and never for a cause.
KINDS = {
    ARRIVED: ("Arrived", "#566785", "#ffffff"),
    Cause.DISPUTE_DEDUCTED: ("Dispute", "#cc7347", INK),
    Cause.REFUND_NETTED: ("Refund", "#1fa08f", INK),
    Cause.FEE_DEDUCTED: ("Fee", "#4f8bdc", INK),
    Cause.LEDGER_ERROR: ("Mistake in the books", "#ba9031", INK),
    Cause.PAID_TWICE: ("Paid twice", "#c65d78", INK),
    Cause.SETTLED_LATER: ("Settled later", "#8f80d8", INK),
    Cause.WRONG_REFERENCE: ("Mistyped payment ID", "#5f9f48", INK),
    Cause.UNKNOWN: ("Not explained", HATCHED, "#e8ecf3"),
}

STYLE = """<style>
.stMainBlockContainer{max-width:1120px;padding-top:1.6rem;padding-bottom:4rem}
.stAppHeader,.stAppToolbar{background:transparent!important;pointer-events:none}
.stAppHeader button,.stAppHeader a{pointer-events:auto}
h1{letter-spacing:-.03em!important;line-height:1.08!important;text-wrap:balance}
h2,h3{letter-spacing:-.015em!important}
.st-key-top{border-bottom:1px solid #2a3240;padding-bottom:.6rem;margin-bottom:.8rem}
.st-key-screen button{background:transparent!important;border:0!important;
  border-radius:0!important;color:#9aa6b8!important;font-weight:500;
  min-height:44px;padding:0 .2rem;margin-left:1.4rem}
.st-key-screen button:hover{color:#e8ecf3!important}
.st-key-screen button[aria-checked=true]{color:#e8ecf3!important;
  box-shadow:inset 0 -2px 0 #4f8bdc}
[class*=st-key-row_]{border-top:1px solid #2a3240;padding-top:.8rem}
.stButton button{min-height:44px;font-weight:600}
.stButton button[kind=primary]{color:#fff}
.stButton button[kind=primary]:hover{background:#3565b5;border-color:#3565b5}
[data-variant=pills][aria-checked=true],
[data-variant=segmented_control][aria-checked=true]{color:#e8ecf3!important}
.st-key-ask{background:#171c26;border:1px solid #2a3240;border-radius:12px;
  padding:1.6rem clamp(1rem,2.6vw,2rem) 1.8rem}
.st-key-ask h1{padding:.2rem 0 .4rem}
.wordmark{font-weight:700;font-size:1.25rem;letter-spacing:-.02em}
.bar{display:flex;gap:2px;height:22px;border-radius:5px;overflow:hidden}
.bar span{min-width:4px}
.bar.big{height:112px;border-radius:10px}
.bar.big>span{display:flex;flex-direction:column;justify-content:flex-end;
  padding:.7rem clamp(8px,1.3vw,16px);white-space:nowrap;min-width:max-content;
  box-sizing:border-box}
.bar.big small{font-size:.95rem;font-weight:500}
.bar.big b{font-size:clamp(15px,1.9vw,24px);line-height:1.2;letter-spacing:-.015em}
.legend{display:flex;flex-wrap:wrap;gap:6px 22px;font-size:.9rem;color:#9aa6b8}
.legend span{display:inline-flex;align-items:center;gap:8px}
.legend i{width:12px;height:12px;border-radius:3px}
.what b{display:block;line-height:1.35;font-weight:600}
.what span{color:#9aa6b8;font-size:.95rem}
.strip{height:3px;border-radius:2px}
[data-testid=stText]{font-family:inherit;white-space:pre-wrap;overflow-wrap:anywhere}
[class*=st-key-proof_]{padding-bottom:.3rem}
[class*=st-key-small_] [data-testid=stText]{font-size:.85rem}
[class*=st-key-small_] [data-testid=stText],
[class*=st-key-small_] [data-testid=stText] *{color:#9aa6b8!important}
@media(max-width:640px){.stMainBlockContainer{padding-top:3.4rem}}
</style>"""


def name_of(kind: str) -> str:
    return KINDS.get(kind, KINDS[Cause.UNKNOWN])[0]


def fill_of(kind: str) -> str:
    return KINDS.get(kind, KINDS[Cause.UNKNOWN])[1]


def bar_html(pieces: Sequence[Piece], big: bool = False) -> str:
    """One payment. Each piece is as wide as its share of the money."""
    if not pieces:
        return ""
    total = sum(piece.paise for piece in pieces)
    drawn = []
    for kind, paise in pieces:
        name, fill, ink = KINDS.get(kind, KINDS[Cause.UNKNOWN])
        words = ""
        if big:
            words = f"<small>{escape(name)}</small><b>{escape(in_rupees(paise))}</b>"
        share = f"flex:{100 * paise / total:.3f} 1 0;background:{fill};color:{ink}"
        drawn.append(f'<span style="{share}">{words}</span>')
    said = ", ".join(f"{name_of(kind)} {in_rupees(paise)}" for kind, paise in pieces)
    size = "bar big" if big else "bar"
    return (
        f'<div class="{size}" role="img" aria-label="{escape(said)}">'
        f"{''.join(drawn)}</div>"
    )


def bar(pieces: Sequence[Piece], big: bool = False) -> None:
    if pieces:
        st.html(bar_html(pieces, big))


def legend(kinds: Iterable[str]) -> None:
    shown = set(kinds)
    st.html(
        '<div class="legend">'
        + "".join(
            f'<span><i style="background:{fill}"></i>{escape(name)}</span>'
            for kind, (name, fill, _) in KINDS.items()
            if kind in shown
        )
        + "</div>"
    )


def what(title: str, todo: str) -> None:
    st.html(
        f'<div class="what"><b>{escape(title)}</b><span>{escape(todo)}</span></div>'
    )


def strip(kind: str) -> None:
    st.html(f'<div class="strip" style="background:{fill_of(kind)}"></div>')


def start_at_the_top(page: int) -> None:
    """Streamlit keeps the old scroll position, so a case could open halfway down.

    The browser runs this again only when the number changes. It is the only script
    here, and nothing but a number may ever be put into it.
    """
    st.html(
        f"<script>/* {int(page)} */"
        "document.querySelector('.stMain')?.scrollTo(0, 0)</script>",
        unsafe_allow_javascript=True,
    )
