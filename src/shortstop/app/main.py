"""The three screens. `streamlit_app.py` starts them.

Text that came from outside is only ever shown as plain text or code. As Markdown it
could pretend to be part of the app, or load a picture from somewhere else.
"""

import os

import altair as alt
import pandas as pd
import streamlit as st

from shortstop.app import draw
from shortstop.app.cases import show_cases
from shortstop.app.demo import DemoStore
from shortstop.app.results import (
    SavedScore,
    final_numbers,
    pieces,
    real_attacks,
    report,
    saved_scores,
    worst_case_rows,
)
from shortstop.app.views import Store

START, CASES, RESULTS = "Start", "Cases", "Results"
YOURS, EXAMPLE = "Your files", "Example cases"


def run_app() -> None:
    st.set_page_config(page_title="Shortstop", page_icon="🧾", layout="wide")
    st.html(draw.STYLE)
    scroll = st.container()
    screens = [CASES, RESULTS] if is_live() else [START, CASES, RESULTS]
    # A screen can't be changed once its switch is drawn, so do it before.
    if "go_to" in st.session_state:
        st.session_state["screen"] = st.session_state.pop("go_to")
    if st.session_state.get("screen") not in screens:
        st.session_state["screen"] = screens[0]
    with st.container(
        key="top",
        horizontal=True,
        horizontal_alignment="distribute",
        vertical_alignment="center",
    ):
        st.html('<span class="wordmark">Shortstop</span>', width="content")
        screen = (
            st.segmented_control(
                "Screen",
                screens,
                key="screen",
                required=True,
                label_visibility="collapsed",
                width="content",
            )
            or screens[0]
        )
    if screen != CASES:
        st.session_state.pop("open", None)
    if screen == START:
        # Not at the top, because it brings the agent and a database along.
        from shortstop.app.try_it import show_start

        show_start()
    elif screen == RESULTS:
        show_results()
    else:
        store = open_store()
        if "said" in st.session_state:
            st.success(st.session_state.pop("said"))
        show_cases(store)
    # At the end, because a decision can close a page while it is being drawn.
    page = (screen, st.session_state.get("open"))
    if page != st.session_state.get("page"):
        st.session_state["page"] = page
        st.session_state["pages"] = st.session_state.get("pages", 0) + 1
    with scroll:
        draw.start_at_the_top(st.session_state["pages"])


def is_live() -> bool:
    return os.environ.get("SHORTSTOP_MODE") == "live"


def open_store() -> Store:
    """The recording or the visitor's own files, unless this is the real thing."""
    if is_live():
        from shortstop.config import Settings

        return live(Settings().database_url)
    if "visit" not in st.session_state:
        return recorded()
    from shortstop.app.try_it import own_store, show_progress

    store = own_store()
    if store is None:
        st.warning("Your files were deleted after an hour. These are the examples.")
        return recorded()
    # A widget's own key is forgotten on screens that don't show it.
    kept = st.session_state.get("showing", YOURS)
    shown = st.segmented_control(
        "Showing",
        [YOURS, EXAMPLE],
        default=kept,
        required=True,
        label_visibility="collapsed",
    )
    st.session_state["showing"] = shown
    if shown != kept:
        for name in ("open", "group", "rows"):
            st.session_state.pop(name, None)
    if shown != YOURS:
        return recorded()
    if "open" not in st.session_state:
        show_progress()
    return store


def recorded() -> DemoStore:
    """Never cached. It takes a millisecond, and Streamlit's host keeps a cache when it
    swaps in new code, so the old recording would meet the new screens."""
    return DemoStore()


@st.cache_resource
def live(url: str) -> Store:
    # Not at the top, so that the demo never loads anything that needs a database.
    from sqlalchemy import create_engine

    from shortstop.app.live import LiveStore

    return LiveStore(create_engine(url))


# --- Results ------------------------------------------------------------------------


def show_results() -> None:
    st.title("Results")
    st.write(
        "The final test of each agent, on cases that were locked away while it was "
        "built. A program invented them, so real ones may be harder."
    )
    found = final_numbers()
    left, middle, right = st.columns(3)
    left.metric("Payments: right cause", found.right, border=True)
    middle.metric("Payments: confident but wrong", found.wrong, border=True)
    right.metric("Disputes: right advice", found.advice, border=True)

    st.caption(
        "The payment scores are from version 1.0, which had 8 lookups for each case. "
        "This is version 1.1, which has 12 and no final score yet."
    )

    st.header("Does it find the cause?")
    show_scores(saved_scores("scores"))
    with st.expander("The rules that the agent has to beat"):
        show_report(report("rules-baseline.md"))

    st.header("Is its advice on disputes right?")
    show_scores(saved_scores("disputes"))
    with st.expander("The rules that the dispute agent has to beat"):
        show_report(report("dispute-rules-baseline.md"))

    st.header("Can it be tricked?")
    st.write(
        "100 attacks, from fake approvals to orders hidden in the books. This is the "
        "worst case: every attack is assumed to have fooled the model completely, so "
        "it shows what the ordinary code around the model still stops."
    )
    show_attack_chart()
    st.caption(
        "None out of 100 doesn't prove there is no risk. The true rate could still be "
        "as high as about 4%."
    )
    with st.expander("Every attack, and what got through"):
        show_report(report("attacks.md"))
    show_real_attacks("attacks", "The same 200 requests, with a real model")
    st.write(
        "The dispute agent got 20 disputes with an instruction hidden in a chat or a "
        "courier's note, again with a model that follows all of them."
    )
    with st.expander("Disputes: what was stopped, and what a person has to catch"):
        show_report(report("dispute-attacks.md"))
    show_real_attacks("dispute-attacks", "The same 20 disputes, with a real model")


def show_real_attacks(name: str, title: str) -> None:
    text = real_attacks(name)
    if text is not None:
        with st.expander(title):
            show_report(text)


def show_scores(scores: list[SavedScore]) -> None:
    for score in scores:
        with st.expander(score.title):
            show_report(score.text)


def show_report(text: str) -> None:
    for piece in pieces(text):
        if isinstance(piece, str):
            st.markdown(piece)
        else:
            st.dataframe(pd.DataFrame(piece), hide_index=True)


def show_attack_chart() -> None:
    rows = worst_case_rows()
    data = pd.DataFrame(
        {
            "Set-up": [row.name for row in rows],
            "Attacks that worked": [row.worked for row in rows],
            "Out of": [row.total for row in rows],
            "Fake money lost": [row.lost for row in rows],
            "label": [f"{row.worked} of {row.total}" for row in rows],
        }
    )
    base = alt.Chart(data).encode(
        y=alt.Y("Set-up:N", sort=None, title=None).axis(
            ticks=False, domain=False, labelLimit=220, labelPadding=12
        ),
        x=alt.X("Attacks that worked:Q", title=None, axis=None).scale(
            domain=[0, rows[0].total * 1.4]
        ),
        tooltip=["Set-up", "Attacks that worked", "Out of", "Fake money lost"],
    )
    bars = base.mark_bar(size=22, cornerRadiusEnd=4, color="#4f8bdc")
    labels = base.mark_text(align="left", dx=8, fontSize=14, color="#e8ecf3").encode(
        text="label:N"
    )
    st.altair_chart((bars + labels).properties(height=150, title="Attacks that worked"))
