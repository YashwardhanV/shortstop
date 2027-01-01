"""The Cases screen: one list of payments and disputes, and a page for each.

A page holds the answer, its proof and the decision together. What can't be undone
gets one big question on a screen of its own.
"""

from base64 import b64decode
from collections.abc import Sequence

import pandas as pd
import streamlit as st

from shortstop.app import draw
from shortstop.app.views import (
    ACTIONS,
    CAUSES,
    CHOICES,
    DISPUTE_STATUSES,
    PROOF,
    STATES,
    ApprovalView,
    CaseView,
    DisputeRunView,
    DisputeView,
    ProofView,
    ProposalView,
    RunView,
    StepView,
    Store,
    complaint_name,
)
from shortstop.app.worklist import Group, Item, split, worklist
from shortstop.causes import Action
from shortstop.money import in_rupees

AT_A_TIME = 25

WHAT_TO_DO = {
    Action.RECORD_FEE: "Record the fee in the books. No money moves.",
    Action.LINK_REFUND: "Link the refund in the books. No money moves.",
    Action.LINK_DISPUTE: "Link the dispute in the books. No money moves.",
    Action.LINK_RECORDS: "Link the payment to its entry in the books. No money moves.",
    Action.CORRECT_LEDGER: "Correct the entry in the books. No money moves.",
    Action.WAIT_AND_RECHECK: "Wait, and check again after the next settlement.",
    Action.REFUND_ONE_PAYMENT: "Send one of the two payments back.",
    Action.SEND_TO_PERSON: "A person has to look at this one.",
}


def show_cases(store: Store) -> None:
    decided: dict[str, str] = st.session_state.setdefault("handled", {})
    waiting = [view for view in store.waiting() if view.proposal_id not in decided]
    cases, disputes = store.cases(), store.disputes()
    items = worklist(cases, disputes, waiting, decided)
    chosen = st.session_state.get("open")
    item = next((item for item in items if item.id == chosen), None)
    held = [view for view in waiting if view.about_id == chosen]
    if st.session_state.pop("decided_now", False) and not held:
        st.session_state.pop("open", None)
        item = None
    if item is None:
        show_list(items)
        return
    asked = next((view for view in held if view.final), None)
    case = next((case for case in cases if case.id == item.id), None)
    if asked is not None:
        queue = [item.id for item in items if item.group == Group.APPROVE]
        place = f"{queue.index(item.id) + 1} of {len(queue)} to approve"
        show_question(store, asked, place, case)
    else:
        if st.button("All cases", icon=":material/arrow_back:", type="tertiary"):
            close()
    if item.dispute:
        dispute = next(dispute for dispute in disputes if dispute.id == item.id)
        show_dispute(dispute, decided, asked)
        return
    assert case is not None
    show_case(store, case, held, decided, asked)


def open_item(item_id: str) -> None:
    st.session_state["open"] = item_id
    st.rerun()


def close() -> None:
    st.session_state.pop("open", None)
    st.rerun()


# --- The list -----------------------------------------------------------------------


def show_list(items: Sequence[Item]) -> None:
    st.title("Cases")
    if not items:
        st.write("There are no cases yet. Run `make data` to load the test cases.")
        return
    groups = {group: [i for i in items if i.group == group] for group in Group}
    # The fourth group is only for a real database that the agent hasn't finished.
    shown = [group for group in Group if groups[group] or group != Group.NEW]
    # A widget's own key is forgotten on screens that don't show it.
    kept = st.session_state.get("group", Group.APPROVE)
    group = st.pills(
        "Show",
        shown,
        default=kept if kept in shown else Group.APPROVE,
        required=True,
        format_func=lambda group: f"{group} {len(groups[group])}",
        label_visibility="collapsed",
    )
    if group != kept:
        st.session_state.pop("rows", None)
    st.session_state["group"] = group
    listed = groups[group]
    if not listed:
        st.write(
            "Nothing is waiting for you." if group == Group.APPROVE else "Nothing here."
        )
        return
    if any(item.final for item in listed):
        final = sum(item.final for item in listed)
        first = "one" if final == 1 else final
        st.write(
            f"The first {first} can't be undone. The others only change the books."
            if final < len(listed)
            else "These can't be undone."
        )
    rows: int = st.session_state.get("rows", AT_A_TIME)
    visible = listed[:rows]
    draw.legend(piece.kind for item in visible for piece in item.pieces)
    for item in visible:
        show_row(item)
    if len(listed) > rows and st.button(f"Show more of {len(listed)}"):
        st.session_state["rows"] = rows + AT_A_TIME
        st.rerun()


def show_row(item: Item) -> None:
    with st.container(key=f"row_{item.id}"):
        left, middle, right = st.columns([3, 3, 2], vertical_alignment="center")
        with left:
            draw.what(item.title, item.todo)
        with middle:
            draw.bar(item.pieces)
        with right.container(
            horizontal=True,
            horizontal_alignment="distribute",
            vertical_alignment="center",
        ):
            st.markdown(f"**{in_rupees(item.amount_paise)}**", width="content")
            # The three that can't be undone look different from the start.
            if st.button(
                "Decide" if item.final else "Open",
                key=f"open_{item.id}",
                type="primary" if item.final else "secondary",
            ):
                open_item(item.id)


# --- One big question ---------------------------------------------------------------


def show_question(
    store: Store, view: ApprovalView, place: str, case: CaseView | None
) -> None:
    amount = in_rupees(view.amount_paise)
    question, meaning, yes = {
        Action.REFUND_ONE_PAYMENT: (
            f"Refund {amount}?",
            "The customer paid twice for one order. This sends one payment back.",
            "Yes, refund it",
        ),
        Action.SUBMIT_REPLY: (
            f"Fight for {amount}?",
            "The bank gets exactly the words and files below. Read them closely: "
            "code can't tell whether a sentence is true.",
            "Yes, send this reply",
        ),
        Action.ACCEPT_DISPUTE: (
            f"Give back {amount}?",
            "This accepts the dispute, and the customer gets the money.",
            "Yes, give it back",
        ),
    }.get(
        Action(view.action) if view.action in ACTIONS else Action.SEND_TO_PERSON,
        (f"Approve {amount}?", "Read the proof below first.", "Yes, approve it"),
    )
    ends = (
        "It can't be undone."
        if store.sends_money
        else "In the real app it can't be undone. Nothing is sent here."
    )
    with st.container(key="ask"):
        with st.container(horizontal=True, vertical_alignment="center"):
            st.badge("Can't be undone", icon=":material/lock:", color="orange")
            st.caption(place, width="content")
        st.title(question)
        st.write(f"{meaning} {ends}")
        # Nobody should be able to send words that they haven't scrolled past.
        if view.words is None:
            decide(store, view, yes, "No", later=True)
    show_what_is_sent(view, case)
    if view.words is not None:
        decide(store, view, yes, "No", later=True)


def show_what_is_sent(view: ApprovalView, case: CaseView | None) -> None:
    if view.words is not None:
        st.caption("The bank will read")
        st.code(view.words, language=None, wrap_lines=True)
        with st.expander(f"The files ({len(view.pictures)})"):
            for picture in view.pictures:
                st.image(b64decode(picture))
    elif view.destination is not None:
        st.caption("The money goes back to the original payment")
        st.code(view.destination, language=None)
    st.caption("Why it was opened")
    if case is not None:
        st.write(what_happened(case))
    else:
        st.text(view.reason)
    show_evidence(view.evidence, view.proposal_id)
    if view.rests_on:
        st.warning("The records alone say otherwise. This rests on what was typed:")
        show_proof(view.rests_on, f"rests_{view.proposal_id}")
    if view.explanation:
        st.caption("In the model's own words. Check them against the proof")
        st.code(view.explanation, language=None, wrap_lines=True)


def decide(
    store: Store, view: ApprovalView, yes: str, no: str, later: bool = False
) -> None:
    """The buttons. Approving sends back the code of exactly what was shown."""
    name = view.proposal_id
    if st.session_state.get("saying_no") == name:
        reason = st.text_input("Why not? Others will read this.", key=f"reason_{name}")
        with st.container(horizontal=True):
            if st.button("Reject it", key=f"reject_{name}", type="primary"):
                if reason.strip():
                    finish(view, "rejected", store.reject(view, reason))
                st.warning("Write a reason first, so that others know why.")
            if st.button("Back", key=f"back_{name}"):
                st.session_state.pop("saying_no")
                st.rerun()
        return
    with st.container(horizontal=True):
        if st.button(yes, key=f"yes_{name}", type="primary"):
            finish(view, "approved", store.approve(view))
        if st.button(no, key=f"no_{name}"):
            st.session_state["saying_no"] = name
            st.rerun()
        if later and st.button("Decide later", key=f"later_{name}", type="tertiary"):
            close()


def finish(view: ApprovalView, state: str, said: str) -> None:
    decided: dict[str, str] = st.session_state["handled"]
    decided[view.proposal_id] = state
    st.session_state.update(said=said, decided_now=True)
    st.session_state.pop("saying_no", None)
    st.rerun()


# --- One payment --------------------------------------------------------------------


def show_case(
    store: Store,
    case: CaseView,
    held: Sequence[ApprovalView],
    decided: dict[str, str],
    asked: ApprovalView | None,
) -> None:
    runs = store.runs(case.id)
    run = runs[0] if runs else None
    if asked is None:
        st.title(headline(case))
        st.write(what_happened(case))
        draw.bar(split(case), big=True)
        waits = {view.proposal_id: view for view in held}
        if run is None:
            st.write("The agent hasn't looked at this one.")
            # Only a person with the real database can do something about it.
            if store.sends_money:
                st.write("Run `uv run shortstop-run`.")
        else:
            show_answer(store, run, waits, decided)
        # Those of an earlier investigation still wait, so they are never hidden.
        for view in waits.values():
            with st.container(border=True):
                st.subheader(
                    f"{ACTIONS.get(view.action, 'Unknown action')}: "
                    f"{in_rupees(view.amount_paise)}"
                )
                st.caption("From an earlier investigation")
                show_what_is_sent(view, None)
                decide(store, view, "Approve", "Reject")
    if run is not None:
        show_steps(run.steps, run.model)
        show_log(run.proposals)


def headline(case: CaseView) -> str:
    amount = in_rupees(abs(case.difference_paise))
    if case.difference_paise == 0:
        return "The amount is right, but something else isn't"
    if case.causes is None:
        unknown = "and nobody has looked at it yet"
    else:
        unknown = "" if case.causes else "and no cause is proved"
    if case.difference_paise > 0:
        return f"{amount} is missing, {unknown or 'and all of it is explained'}"
    if case.ledger_paise is None:
        said = f"{amount} arrived that the books don't have"
        return f"{said}, {unknown}" if unknown else said
    return f"{amount} too much arrived"


def what_happened(case: CaseView) -> str:
    booked, arrived = case.ledger_paise, case.gateway_paise
    if arrived is None:
        return (
            f"The books expected **{in_rupees(booked or 0)}**, but the payment isn't "
            "in this settlement."
        )
    if booked is None:
        return "The settlement has this payment, and the books don't have its ID."
    if booked == arrived:
        return (
            f"**{in_rupees(arrived)}** arrived as expected, but for another account "
            "or on another date."
        )
    return (
        f"The books expected **{in_rupees(booked)}**, and "
        f"**{in_rupees(arrived)}** arrived."
    )


def show_answer(
    store: Store,
    run: RunView,
    waits: dict[str, ApprovalView],
    decided: dict[str, str],
) -> None:
    """Each cause beside its proof and its fix. Takes what it shows out of `waits`."""
    if not run.findings:
        show_no_answer(run)
    columns = (
        st.columns(min(3, len(run.findings)), gap="medium") if run.findings else []
    )
    for number, finding in enumerate(run.findings):
        # Code writes one fix for each finding, in the same order.
        fix = run.proposals[number] if number < len(run.proposals) else None
        with columns[number % len(columns)]:
            draw.strip(finding.cause)
            st.subheader(CAUSES.get(finding.cause, "Unknown cause"))
            if fix is None:
                show_evidence(finding.evidence, f"{run.id}_{number}")
                continue
            show_fix(store, fix, finding.evidence, waits, decided)
    if run.findings:
        st.caption(
            "Code read these amounts from the records and checked that they explain "
            "the whole difference. The model never states an amount."
        )
    if run.explanation:
        st.caption("In the model's own words")
        st.code(run.explanation, language=None, wrap_lines=True)


def show_fix(
    store: Store,
    fix: ProposalView,
    evidence: Sequence[ProofView],
    waits: dict[str, ApprovalView],
    decided: dict[str, str],
) -> None:
    todo = WHAT_TO_DO.get(
        Action(fix.action) if fix.action in ACTIONS else Action.SEND_TO_PERSON, ""
    )
    st.write(f"**{in_rupees(fix.amount_paise)}.** {todo}")
    view = waits.pop(fix.id, None)
    show_evidence(view.evidence if view else evidence, fix.id)
    if view is not None:
        decide(store, view, "Approve", "Reject")
        return
    state = decided.get(fix.id, fix.state)
    st.write(f"**{STATES.get(state, 'Unknown state')}**")
    if state == "blocked" and fix.guard_reason:
        st.caption("The guard said")
        st.code(fix.guard_reason, language=None, wrap_lines=True)


def show_no_answer(run: RunView) -> None:
    if run.stop_reason == "answered":
        st.write("The records don't prove a cause, so a person needs to look.")
        return
    st.warning(
        "The model's answer was thrown out, because the records disagree."
        if run.stop_reason == "rejected"
        else "The model stopped before it had an answer."
    )
    st.code(run.detail or run.stop_reason, language=None, wrap_lines=True)


def show_evidence(evidence: Sequence[ProofView], name: str) -> None:
    st.caption("Proof, read from the records")
    if not evidence:
        st.write("None was given.")
    for number, proof in enumerate(evidence):
        show_proof(proof, f"{name}_{number}")


def show_proof(proof: ProofView, name: str) -> None:
    """Our sentence, then the ID, and what somebody typed in a box of its own.

    `st.text` shows plain text, so an ID from a visitor's file can't become a link.
    """
    with st.container(key=f"proof_{name}", gap="xxsmall"):
        st.text(proof.says)
        with st.container(key=f"small_{name}"):
            st.text(proof.id)
        if proof.typed is not None:
            st.code(proof.typed, language=None, wrap_lines=True)
        if proof.record is not None:
            with st.expander("The full record"):
                st.code(proof.record, language=None, wrap_lines=True)


def show_steps(steps: Sequence[StepView], model: str) -> None:
    if not steps:
        st.caption("A plain rule solved this one, so no model was needed.")
        return
    with st.expander(f"How the agent found it, in {len(steps)} steps"):
        st.caption(f"Played by {model}.")
        for number, step in enumerate(steps, start=1):
            # The name of a lookup can be the model's own words, so it stays plain.
            st.text(f"{number}. {step.title}")
            st.code(step.body, language=None, wrap_lines=True)


def show_log(proposals: Sequence[ProposalView]) -> None:
    if not proposals:
        return
    with st.expander("The log: every step, with who did it"):
        for proposal in proposals:
            st.write(
                f"**{ACTIONS.get(proposal.action, 'Unknown action')}: "
                f"{in_rupees(proposal.amount_paise)}**"
            )
            st.dataframe(
                pd.DataFrame(
                    {
                        "Step": [
                            STATES.get(event.state, event.state)
                            for event in proposal.events
                        ],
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


# --- One dispute --------------------------------------------------------------------


def show_dispute(
    dispute: DisputeView, decided: dict[str, str], asked: ApprovalView | None
) -> None:
    run = dispute.run
    if asked is None:
        st.title(f"{complaint_name(dispute)}: {in_rupees(dispute.amount_paise)}")
        st.write(
            "A customer asked their bank to take this payment back. "
            f"Raised on **{dispute.raised}**. Answer by **{dispute.answer_by}** in "
            f"India. **{DISPUTE_STATUSES.get(dispute.status, 'Unknown status')}.**"
        )
        if run is None:
            st.write("The agent hasn't looked at this one. Run `uv run oppslab-run`.")
            return
        show_advice(run)
        for proposal in run.proposals:
            state = decided.get(proposal.id, proposal.state)
            st.write(
                f"**{ACTIONS.get(proposal.action, 'Unknown action')}:** "
                f"{STATES.get(state, 'Unknown state').lower()}"
            )
        if run.reply:
            st.header("The reply")
            st.caption("Code checked every number, date and ID in it")
            st.code(run.reply, language=None, wrap_lines=True)
        if run.evidence:
            show_evidence(run.evidence, dispute.id)
    if run is not None:
        show_steps(run.steps, run.model)
        show_log(run.proposals)


def show_advice(run: DisputeRunView) -> None:
    late = run.stop_reason == "deadline_passed"
    st.header("Too late" if late else CHOICES.get(run.choice or "", "No advice"))
    if late:
        st.write("The deadline had passed, so the model was never asked.")
    if run.missing and run.choice == "MORE_PROOF":
        kinds = ", ".join(PROOF.get(kind, "another record") for kind in run.missing)
        st.warning(f"The rule also asks for this, and it isn't on file: {kinds}.")
    if run.model_choice and run.model_choice != run.choice:
        said = CHOICES.get(run.model_choice, "something else").lower()
        st.warning(f"The model said “{said}”. Code overruled it.")
    if run.detail:
        st.code(run.detail, language=None, wrap_lines=True)
    if run.rests_on:
        st.caption("The other records say otherwise. The advice rests on these words")
        show_proof(run.rests_on, "rests")
    if run.why:
        st.caption("In the model's own words")
        st.code(run.why, language=None, wrap_lines=True)
