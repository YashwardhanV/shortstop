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

HATCHED = "repeating-linear-gradient(135deg, #fff 0 6px, #d5d9e8 6px 12px)"

# What each piece is called, its colour, and a text colour that can be read on it.
KINDS = {
    ARRIVED: ("Arrived", "#1d2a6b", "#ffffff"),
    Cause.DISPUTE_DEDUCTED: ("Dispute", "#ff7a4d", "#1b0f08"),
    Cause.REFUND_NETTED: ("Refund", "#ffc247", "#1b1405"),
    Cause.FEE_DEDUCTED: ("Fee", "#9db2ff", "#0e1640"),
    Cause.PAID_TWICE: ("Paid twice", "#2fb8a6", "#04211d"),
    Cause.SETTLED_LATER: ("Settled later", "#5a68ad", "#ffffff"),
    Cause.LEDGER_ERROR: ("Mistake in the books", "#cbd0df", "#15182b"),
    Cause.WRONG_REFERENCE: ("Mistyped payment ID", "#e3b7f0", "#2a0f33"),
    Cause.UNKNOWN: ("Not explained", HATCHED, "#15182b"),
}

STYLE = """<style>
.stMainBlockContainer{max-width:1180px;padding-top:1.6rem;padding-bottom:4rem}
.stAppHeader,.stAppToolbar{background:transparent!important;pointer-events:none}
.stAppHeader button,.stAppHeader a{pointer-events:auto}
h1{letter-spacing:-.04em!important;line-height:1.02!important;text-wrap:balance}
h2,h3{letter-spacing:-.02em!important}
.st-key-screen button{background:transparent!important;border:0!important;
  border-radius:0!important;color:#15182b!important;font-weight:600;
  min-height:44px;padding:0 .2rem;margin-left:1.4rem}
.st-key-screen button:hover{box-shadow:inset 0 -4px 0 #c9cddd}
.st-key-screen button[aria-checked=true],
.st-key-screen button[kind$=Active]{box-shadow:inset 0 -4px 0 #1d2a6b}
[class*=st-key-row_]{border-top:1px solid #dde1ec;padding-top:.8rem}
.stButton button{min-height:44px;font-weight:700}
.wordmark{font-weight:800;font-size:1.35rem;letter-spacing:-.02em}
.bar{display:flex;gap:3px;height:28px;border-radius:6px;overflow:hidden}
.bar span{min-width:4px}
.bar.big{height:150px;border-radius:12px}
.bar.big>span{display:flex;flex-direction:column;justify-content:flex-end;
  padding:.8rem clamp(8px,1.3vw,16px);white-space:nowrap;min-width:max-content;
  box-sizing:border-box}
.bar.big small{font-size:1rem;font-weight:600}
.bar.big b{font-size:clamp(15px,2.2vw,28px);line-height:1.15;letter-spacing:-.02em}
.legend{display:flex;flex-wrap:wrap;gap:6px 22px;font-size:.94rem}
.legend span{display:inline-flex;align-items:center;gap:8px}
.legend i{width:16px;height:16px;border-radius:4px;box-shadow:inset 0 0 0 1px #15182b22}
.what b{display:block;line-height:1.3}
.what span{color:#4a5070}
.strip{height:6px;border-radius:3px}
@media(max-width:640px){.stMainBlockContainer{padding-top:3.4rem}}
</style>"""

# The whole page turns yellow for what can't be undone.
QUESTION_STYLE = """<style>
.stApp{background:#ffd93b}
h1{font-size:clamp(2.6rem,8.4vw,6.6rem)!important;line-height:.95!important;
  letter-spacing:-.05em!important}
.st-key-screen button[aria-checked=true],
.st-key-screen button[kind$=Active]{box-shadow:inset 0 -4px 0 #17130a}
.st-key-screen button:hover{box-shadow:inset 0 -4px 0 #17130a55}
.st-key-proof{background:#fff;border-radius:20px;padding:1.4rem 1.6rem}
.st-key-ask .stMarkdown p{font-size:1.25rem}
.stExpander details{background:#fff}
[class*=st-key-ask] button{min-height:60px;padding:0 1.8rem;border-radius:30px;
  border:2px solid #17130a;background:transparent;color:#17130a}
[class*=st-key-ask] button[kind=primary]{background:#17130a;color:#fff}
[class*=st-key-ask] button p{font-size:1.15rem;font-weight:700}
[class*=st-key-ask] button[kind=tertiary]{border:0;text-decoration:underline;
  text-underline-offset:5px}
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
