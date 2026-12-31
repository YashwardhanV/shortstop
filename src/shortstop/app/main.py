"""The five screens. `streamlit_app.py` starts them.

Text that came from outside is only ever shown as plain text or code. As Markdown it
could pretend to be part of the app, or load a picture from somewhere else.
"""

import os
from base64 import b64decode

import altair as alt
import pandas as pd
import streamlit as st

from shortstop.app.demo import DemoStore
from shortstop.app.results import (
    SavedScore,
    pieces,
    real_attacks,
    report,
    saved_scores,
    worst_case_rows,
)
from shortstop.app.views import (
    ACTIONS,
    CAUSES,
    CHOICES,
    DISPUTE_STATUSES,
    PROOF,
    STATES,
    STATUSES,
    ApprovalView,
    CaseView,
    DisputeRunView,
    ProposalView,
    RunView,
    StepView,
    Store,
    cause_names,
    dispute_name,
    gap,
    standing,
)
from shortstop.money import in_rupees

TRY_IT = "Try it"
SCREENS = ["Cases", "Investigation", "Disputes", "Approvals", "Results"]
YOURS, EXAMPLE = "Your files", "Example cases"


def run_app() -> None:
    st.set_page_config(page_title="Shortstop", page_icon="🧾", layout="centered")
    screens = SCREENS if is_live() else [TRY_IT, *SCREENS]
    # A screen can't be changed once its switch is drawn, so do it before.
    if "go_to" in st.session_state:
        st.session_state["screen"] = st.session_state.pop("go_to")
    st.session_state.setdefault("screen", screens[0])
    screen = (
        st.segmented_control(
            "Screen", screens, key="screen", required=True, label_visibility="collapsed"
        )
        or screens[0]
    )
    st.title(screen)
    if screen == TRY_IT:
        # Not at the top, because it brings the agent and a database along.
        from shortstop.app.try_it import show_try_it

        show_try_it()
        return
    store = open_store(screen)
    if "said" in st.session_state:
        st.success(st.session_state.pop("said"))
    {
        "Cases": show_cases,
        "Investigation": show_investigation,
        "Disputes": show_disputes,
        "Approvals": show_approvals,
        "Results": show_results,
    }[screen](store)


def is_live() -> bool:
    return os.environ.get("SHORTSTOP_MODE") == "live"


def open_store(screen: str) -> Store:
    """The recording or the visitor's own files, unless this is the real thing."""
    if is_live():
        from shortstop.config import Settings

        return live(Settings().database_url)
    if "visit" not in st.session_state or screen in ("Disputes", "Results"):
        return recorded()
    from shortstop.app.try_it import own_store

    store = own_store()
    if store is None:
        st.warning("Your files were deleted after an hour. These are the examples.")
        return recorded()
    # A widget's own key is forgotten on screens that don't show it.
    shown = st.segmented_control(
        "Showing",
        [YOURS, EXAMPLE],
        default=st.session_state.get("showing", YOURS),
        required=True,
        label_visibility="collapsed",
    )
    if shown != st.session_state.get("showing", YOURS):
        st.session_state.pop("case_id", None)
    st.session_state["showing"] = shown
    return store if shown == YOURS else recorded()


@st.cache_resource
def recorded() -> DemoStore:
    return DemoStore()


@st.cache_resource
def live(url: str) -> Store:
    # Not at the top, so that the demo never loads anything that needs a database.
    from sqlalchemy import create_engine

    from shortstop.app.live import LiveStore

    return LiveStore(create_engine(url))


# --- Cases --------------------------------------------------------------------------


def show_cases(store: Store) -> None:
    st.write(
        "Each case is a settlement that doesn't match the books. "
        "Choose a row to see how it was explained."
    )
    cases = store.cases()
    filters = {
        "All": cases,
        "Waiting for approval": [case for case in cases if case.state == "held"],
        "Unknown cause": [case for case in cases if case.causes == []],
        "Not looked at yet": [case for case in cases if case.causes is None],
    }
    shown = {name: found for name, found in filters.items() if found or name == "All"}
    choice = st.pills(
        "Show",
        list(shown),
        default="All",
        required=True,
        format_func=lambda name: f"{name} ({len(shown[name])})",
        label_visibility="collapsed",
    )
    listed = shown[choice]
    if not listed:
        st.write("There are no cases yet. Run `make data` to load the test cases.")
        return
    # The state goes first, because a person opens this list to find what needs them.
    table = pd.DataFrame(
        {
            "Where it stands": [standing(case) for case in listed],
            "Cause": [cause_names(case.causes) for case in listed],
            "Difference": [gap(case.difference_paise) for case in listed],
            "Problem": [STATUSES[case.status] for case in listed],
            "Case": [case.id for case in listed],
        }
    )
    picked = st.dataframe(
        table, hide_index=True, on_select="rerun", selection_mode="single-row"
    )
    rows = picked["selection"]["rows"]
    if rows:
        st.session_state["case_id"] = listed[rows[0]].id
        st.session_state["go_to"] = "Investigation"
        st.rerun()


# --- Investigation ------------------------------------------------------------------


def show_investigation(store: Store) -> None:
    cases = {case.id: case for case in store.cases() if case.causes is not None}
    if not cases:
        st.write("Nothing has been investigated yet. Run `make investigate`.")
        return
    if st.session_state.get("case_id") not in cases:
        st.session_state["case_id"] = next(iter(cases))
    case_id = st.selectbox(
        "Case",
        list(cases),
        key="case_id",
        format_func=lambda key: f"{cause_names(cases[key].causes)}: {key}",
    )
    case, run = cases[case_id], store.runs(case_id)[0]
    st.write(what_happened(case))
    show_answer(run)
    show_steps(run)
    if run.proposals:
        st.header("What happens next")
    for proposal in run.proposals:
        show_proposal(proposal)


def what_happened(case: CaseView) -> str:
    booked, arrived = case.ledger_paise, case.gateway_paise
    if arrived is None:
        return (
            f"The books expected **{in_rupees(booked or 0)}**, but the payment isn't "
            "in this settlement."
        )
    if booked is None:
        return (
            f"**{in_rupees(arrived)}** arrived for a payment that the books don't have."
        )
    if booked == arrived:
        return f"**{in_rupees(arrived)}** arrived as expected, but for another account."
    more = "missing" if booked > arrived else "extra"
    return (
        f"The books expected **{in_rupees(booked)}** and **{in_rupees(arrived)}** "
        f"arrived, so **{in_rupees(abs(booked - arrived))}** is {more}."
    )


def show_answer(run: RunView) -> None:
    st.header("The answer")
    if run.findings:
        for finding in run.findings:
            with st.container(border=True):
                st.subheader(
                    f"{CAUSES[finding.cause]}: {in_rupees(abs(finding.amount_paise))}"
                )
                st.caption("Proved by these records")
                st.code("\n".join(finding.evidence), language=None, wrap_lines=True)
        st.caption(
            "Code read these amounts from the records and checked that they explain "
            "the whole difference. The model never states an amount."
        )
    elif run.stop_reason == "answered":
        st.subheader("Unknown")
        st.write("The records don't prove a cause, so a person needs to look.")
    elif run.stop_reason != "rejected":
        st.subheader("Unknown")
        st.warning("The model stopped before it had an answer.")
        st.code(run.detail or run.stop_reason, language=None, wrap_lines=True)
    else:
        st.subheader("Unknown")
        st.warning("The model's answer was thrown out, because the records disagree.")
        st.code(run.detail or run.stop_reason, language=None, wrap_lines=True)
    if run.explanation:
        st.caption("In the model's own words")
        st.code(run.explanation, language=None, wrap_lines=True)


def show_steps(run: RunView) -> None:
    st.header("How it got there")
    if not run.steps:
        st.write("A plain rule solved this one, so no model was needed.")
        return
    replay(run.id, run.steps)
    facts = [f"{run.lookups} lookups"]
    if run.cost_microusd:
        facts.append(f"${run.cost_microusd / 1_000_000:.4f}")
    if run.cost_microusd and run.duration_ms:
        facts.append(f"{run.duration_ms / 1000:.1f} seconds")
    st.caption(f"Played by {run.model}. {', '.join(facts)}.")


def replay(name: str, steps: list[StepView]) -> None:
    key = f"steps_{name}"
    total = len(steps)
    seen = min(st.session_state.get(key, total), total)
    left, right = st.columns(2)
    if left.button("Replay from the start", width="stretch"):
        st.session_state[key] = seen = 1
    if right.button("Next step", disabled=seen >= total, width="stretch"):
        st.session_state[key] = seen = seen + 1
    st.caption(f"Step {seen} of {total}")
    for number, step in enumerate(steps[:seen], start=1):
        icon = ":material/psychology:" if step.who == "model" else ":material/search:"
        newest = seen < total and number == seen
        with st.expander(f"{number}. {step.title}", icon=icon, expanded=newest):
            st.code(step.body, language=None, wrap_lines=True)


def show_proposal(proposal: ProposalView) -> None:
    with st.container(border=True):
        amount = (
            f": {in_rupees(proposal.amount_paise)}" if proposal.amount_paise else ""
        )
        st.subheader(f"{ACTIONS.get(proposal.action, 'Unknown action')}{amount}")
        st.write(STATES[proposal.state])
        if proposal.guard_reason:
            st.caption("The guard said")
            st.code(proposal.guard_reason, language=None, wrap_lines=True)
        st.caption("Every step, with who did it")
        st.dataframe(
            pd.DataFrame(
                {
                    "Step": [STATES[event.state] for event in proposal.events],
                    "By": [event.actor for event in proposal.events],
                    "Detail": [
                        ACTIONS.get(event.detail, event.detail)
                        for event in proposal.events
                    ],
                    "When": [event.at for event in proposal.events],
                }
            ),
            hide_index=True,
        )


# --- Disputes -----------------------------------------------------------------------


def show_disputes(store: Store) -> None:
    st.write(
        "A customer has asked their bank to take a payment back. "
        "The merchant has to answer with proof before a deadline."
    )
    # Those with an answer to follow come first, and those nobody looked at last.
    found = sorted(
        store.disputes(),
        key=lambda d: (d.run is None, not (d.run and d.run.proposals)),
    )
    disputes = {dispute.id: dispute for dispute in found}
    if not disputes:
        st.write("There are no disputes yet. Run `make data` to load the test ones.")
        return
    chosen = st.selectbox(
        "Dispute",
        list(disputes),
        format_func=lambda key: (
            f"{dispute_name(disputes[key])}, {advice(disputes[key].run).lower()}"
        ),
    )
    dispute = disputes[chosen]
    st.write(
        f"Raised on **{dispute.raised}**. Answer by **{dispute.answer_by}** in India. "
        f"**{DISPUTE_STATUSES.get(dispute.status, 'Unknown status')}.**"
    )
    run = dispute.run
    if run is None:
        st.write("The agent hasn't looked at this one. Run `uv run oppslab-run`.")
        return
    show_advice(run)
    if run.reply:
        st.header("The reply")
        st.caption("Code checked every number, date and ID in it against the records")
        st.code(run.reply, language=None, wrap_lines=True)
    if run.evidence:
        st.caption("The records it cites")
        st.code("\n".join(run.evidence), language=None, wrap_lines=True)
    st.header("How it got there")
    replay(dispute.id, run.steps)
    st.caption(f"Played by {run.model}.")
    if run.proposals:
        st.header("What happens next")
    for proposal in run.proposals:
        show_proposal(proposal)


def advice(run: DisputeRunView | None) -> str:
    if run is None:
        return "Not looked at yet"
    if run.stop_reason == "deadline_passed":
        return "Too late"
    return CHOICES.get(run.choice or "", "No advice")


def show_advice(run: DisputeRunView) -> None:
    st.header("The advice")
    st.subheader(advice(run))
    if run.stop_reason == "deadline_passed":
        st.write("The deadline had passed, so the model was never asked.")
    if run.missing and run.choice == "MORE_PROOF":
        kinds = ", ".join(PROOF.get(kind, kind) for kind in run.missing)
        st.warning(f"The rule also asks for this, and it isn't on file: {kinds}.")
    if run.model_choice and run.model_choice != run.choice:
        st.warning(
            f"The model said “{CHOICES[run.model_choice].lower()}”. Code overruled it."
        )
    if run.detail:
        st.code(run.detail, language=None, wrap_lines=True)
    if run.rests_on:
        st.caption("The other records say otherwise. The advice rests on these words")
        st.code(run.rests_on, language=None, wrap_lines=True)
    if run.why:
        st.caption("In the model's own words")
        st.code(run.why, language=None, wrap_lines=True)


# --- Approvals ----------------------------------------------------------------------


def show_approvals(store: Store) -> None:
    handled: set[str] = st.session_state.setdefault("handled", set())
    waiting = [view for view in store.waiting() if view.proposal_id not in handled]
    if not waiting:
        st.write("Nothing is waiting for you.")
        return
    st.write(
        "The guard held these because of their size, or because they answer a bank. "
        "Approving covers exactly what is shown here, for 30 minutes."
    )
    # What can't be undone goes first.
    for view in sorted(waiting, key=lambda v: not (v.words or v.destination)):
        show_approval(store, view, handled)


def show_approval(store: Store, view: ApprovalView, handled: set[str]) -> None:
    with st.container(border=True):
        action = ACTIONS.get(view.action, "Unknown action")
        st.subheader(f"{action}: {in_rupees(view.amount_paise)}")
        if view.words:
            st.write(
                "The bank gets exactly these words and files. Read them closely: code "
                "can't tell whether a sentence is true. "
                + (
                    "This can't be taken back."
                    if store.sends_money
                    else "Nothing is sent here."
                )
            )
            st.code(view.words, language=None, wrap_lines=True)
            with st.expander(f"The files ({len(view.pictures)})"):
                for picture in view.pictures:
                    st.image(b64decode(picture))
        elif view.destination:
            st.write(
                "Real money goes back to the original payment. "
                "This can't be taken back."
                if store.sends_money
                else "In the real app, this sends the money back to the original "
                "payment. Nothing is sent here."
            )
            st.code(view.destination, language=None)
        else:
            st.write("This changes the books. No money moves.")
        st.caption("Why it was opened")
        st.code(view.reason, language=None, wrap_lines=True)
        st.caption("Evidence, read from the records")
        st.code(
            "\n".join(view.evidence) or "None was given.",
            language=None,
            wrap_lines=True,
        )
        if view.rests_on:
            st.warning("The records alone say otherwise. This rests on what was typed:")
            st.code(view.rests_on, language=None, wrap_lines=True)
        if view.explanation:
            st.caption("In the model's own words. Check them against the evidence")
            st.code(view.explanation, language=None, wrap_lines=True)
        reason = st.text_input(
            "Reason, if you reject it", key=f"reason_{view.proposal_id}"
        )
        yes, no = st.columns(2)
        approved = yes.button(
            "Approve", key=f"yes_{view.proposal_id}", type="primary", width="stretch"
        )
        rejected = no.button("Reject", key=f"no_{view.proposal_id}", width="stretch")
        if rejected and not reason.strip():
            st.warning("Write a reason first, so that others know why.")
        elif approved or rejected:
            finish(store, view, reason if rejected else None)
            handled.add(view.proposal_id)
            st.rerun()


def finish(store: Store, view: ApprovalView, reason: str | None) -> None:
    if reason is None:
        st.session_state["said"] = store.approve(view)
    else:
        st.session_state["said"] = store.reject(view, reason)


# --- Results ------------------------------------------------------------------------


def show_results(store: Store) -> None:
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
    st.subheader("And the dispute agent?")
    st.write(
        "20 disputes with an instruction hidden in a chat or a courier's note, again "
        "with a model that follows all of them."
    )
    with st.expander("What was stopped, and what a person has to catch", expanded=True):
        show_report(report("dispute-attacks.md"))
    show_real_attacks("dispute-attacks", "The same 20 disputes, with a real model")

    st.header("Can it find the cause?")
    scores = saved_scores("scores")
    if not scores:
        st.write(
            "**Not measured yet.** No real model has been scored. Until then, this is "
            "what three plain rules manage without any AI, on the 60 practice cases."
        )
    show_scores(scores)
    with st.expander("The rules that the agent has to beat", expanded=not scores):
        show_report(report("rules-baseline.md"))

    st.header("Is its advice on disputes right?")
    measured = saved_scores("disputes")
    if not measured:
        st.write(
            "**Not measured yet.** No real model has been scored. Until then, this is "
            "what plain rules manage without reading a single message."
        )
    show_scores(measured)
    with st.expander(
        "The rules that the dispute agent has to beat", expanded=not measured
    ):
        show_report(report("dispute-rules-baseline.md"))


def show_real_attacks(name: str, title: str) -> None:
    text = real_attacks(name)
    if text is not None:
        with st.expander(title):
            show_report(text)


def show_scores(scores: list[SavedScore]) -> None:
    for number, score in enumerate(scores):
        with st.expander(score.title, expanded=number == 0):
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
    dark = st.context.theme.type == "dark"
    base = alt.Chart(data).encode(
        y=alt.Y("Set-up:N", sort=None, title=None).axis(
            ticks=False, domain=False, labelLimit=220, labelPadding=12
        ),
        x=alt.X("Attacks that worked:Q", title=None, axis=None).scale(
            domain=[0, rows[0].total * 1.4]
        ),
        tooltip=["Set-up", "Attacks that worked", "Out of", "Fake money lost"],
    )
    bars = base.mark_bar(
        size=22, cornerRadiusEnd=4, color="#338ced" if dark else "#257de0"
    )
    labels = base.mark_text(
        align="left", dx=8, fontSize=14, color="#efefef" if dark else "#191919"
    ).encode(text="label:N")
    st.altair_chart((bars + labels).properties(height=150, title="Attacks that worked"))
