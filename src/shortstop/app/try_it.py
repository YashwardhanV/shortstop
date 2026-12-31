"""The first screen, where a visitor tries Shortstop on their own files.

It runs the real thing: plain rules, the agent, the proof check, the guard and the
approvals, on a database that only this visitor has. No payment key is ever here.
"""

from datetime import UTC, datetime
from pathlib import Path
from uuid import UUID

import streamlit as st
from pydantic import SecretStr
from streamlit.errors import StreamlitSecretNotFoundError

from shortstop.app import draw
from shortstop.app.demo import DemoStore
from shortstop.app.live import LiveStore
from shortstop.app.views import ApprovalView, CaseView, DisputeView
from shortstop.app.worklist import split
from shortstop.approvals import approve, reject
from shortstop.config import Settings
from shortstop.investigator import Model
from shortstop.modes import chosen_model
from shortstop.money import in_rupees
from shortstop.uploads import FileProblem, Upload, match, read_books, read_report
from shortstop.visits import (
    AI_CASES_A_VISITOR,
    Allowance,
    Visit,
    Visits,
    explain_all,
    own_server,
)

SAMPLES = Path(__file__).with_name("samples")
# The payment in the headline. It is one of the example cases.
EXAMPLE = "case_EyjChdmNGOBKSd"
REPORT, BOOKS = "settlement-report.csv", "books.csv"

COLUMNS = """\
Both are CSV files with a header row. Amounts are in rupees, like 1499.50.

**Settlement report**, one row for each line that the gateway settled:
- needed: `entity_id`, `type`, `amount`, `settlement_id`, `settled_at`
- useful: `fee`, `credit`, `debit`, `payment_id`, `order_id`, `dispute_id`, \
`account_number`, `created_at`
- `type` is payment, refund, transfer or adjustment. On a payment's row `entity_id` is \
the payment. On the others, `payment_id` says which payment it is about.

**Books**, one row for each entry:
- needed: `reference` (the payment's ID), `type`, `amount`, `date`
- useful: `account_number`, `description`
- `type` is PAYMENT, FEE, REFUND or TRANSFER
"""


class VisitStore(LiveStore):
    """A visitor's own database. Approving is real, but nothing sends it."""

    sends_money = False

    def disputes(self) -> list[DisputeView]:
        return []

    def approve(self, view: ApprovalView) -> str:
        approve(
            self.engine,
            UUID(view.proposal_id),
            view.code,
            "visitor",
            datetime.now(UTC),
        )
        return "Approved, and written in the audit log. Nothing is sent from here."

    def reject(self, view: ApprovalView, reason: str) -> str:
        reject(
            self.engine,
            UUID(view.proposal_id),
            "visitor",
            reason[:300],
            datetime.now(UTC),
        )
        return "Rejected, and written in the audit log."


@st.cache_resource(show_spinner="Starting the database…")
def open_visits() -> Visits:
    return Visits(own_server())


def the_model() -> Model | None:
    """The agent's model, or None without a key. A new key works straight away."""
    key = the_key()
    return model_with(key) if key else None


def the_key() -> str | None:
    """From the app's secrets on Streamlit, or else from the environment."""
    try:
        key = st.secrets.get("GEMINI_API_KEY")
    except StreamlitSecretNotFoundError:
        key = None
    if not key:
        found = Settings().gemini_api_key
        key = found.get_secret_value() if found else ""
    # A key that is pasted by hand often has a space beside it.
    return str(key).strip() or None


@st.cache_resource(show_spinner="Starting the agent…")
def model_with(key: str) -> Model | None:
    """One for everybody, so that together they keep to the key's limit a minute."""
    settings = Settings().model_copy(update={"gemini_api_key": SecretStr(key)})
    return chosen_model(settings, None)


@st.cache_resource
def the_allowance() -> Allowance:
    return Allowance()


def own_store() -> VisitStore | None:
    """The visitor's files, or None when they were deleted."""
    visit: Visit = st.session_state["visit"]
    if open_visits().is_open(visit):
        return VisitStore(visit.engine)
    for name in ("visit", "showing", "open"):
        st.session_state.pop(name, None)
    return None


@st.cache_resource
def example() -> CaseView:
    return next(case for case in DemoStore().cases() if case.id == EXAMPLE)


def show_start() -> None:
    shown = example()
    st.title(f"You expected {in_rupees(shown.ledger_paise or 0)}. See where it went.")
    draw.bar(split(shown), big=True)
    st.write(
        "Shortstop compares your settlement report with your books, finds the "
        "payments that don't match, and proves why."
    )
    if st.button("Use the sample files", type="primary"):
        st.session_state["files"] = (
            (SAMPLES / REPORT).read_bytes(),
            (SAMPLES / BOOKS).read_bytes(),
        )
        st.session_state.pop("visit", None)
        st.session_state["go"] = True
    with st.expander("Or upload your own two CSV files"):
        report = st.file_uploader("Settlement report", type="csv", max_upload_size=1)
        books = st.file_uploader("Books", type="csv", max_upload_size=1)
        st.caption(
            "Leave out real customers' data. The AI runs on a free Gemini key, and "
            "Google may use what it is sent. Your files are deleted after an hour."
        )
        if st.button("Read my files", disabled=not (report and books)):
            assert report and books
            st.session_state["files"] = (report.getvalue(), books.getvalue())
            st.session_state.pop("visit", None)
        left, right = st.columns(2)
        for column, name in ((left, REPORT), (right, BOOKS)):
            column.download_button(
                f"Sample {name}",
                (SAMPLES / name).read_bytes(),
                name,
                "text/csv",
                width="stretch",
            )
        with st.popover("Which columns do they need?", width="stretch"):
            st.markdown(COLUMNS)
    if "files" in st.session_state:
        try:
            show_files(*st.session_state["files"])
        except FileProblem as problem:
            # Plain text, because part of it comes from the file.
            st.error("These files can't be used.")
            st.code(str(problem), language=None, wrap_lines=True)


def show_files(report_file: bytes, books_file: bytes) -> None:
    report, entries = read_report(report_file), read_books(books_file)
    settlements = [name for name, _ in report.settlements]
    chosen = settlements[0]
    if len(settlements) > 1:
        chosen = st.selectbox(
            "Settlement to check",
            settlements,
            help="Later settlements are used to look for payments that came late.",
        )
    if st.session_state.get("checked") != chosen:
        st.session_state["checked"] = chosen
        st.session_state.pop("visit", None)
    upload = match(report, entries, chosen)
    for left_out in upload.left_out:
        st.caption(left_out)
    if not upload.cases:
        st.success(f"All {upload.matched} payments match the books.")
        return
    st.write(outcome(upload))
    visit: Visit | None = st.session_state.get("visit")
    if visit is not None and not open_visits().is_open(visit):
        visit = None
    start = st.session_state.pop("go", False)
    if visit is None and not start:
        start = st.button("Find out why", type="primary")
    if start and visit is None:
        old: Visit | None = st.session_state.pop("old_visit", None)
        if old is not None:
            open_visits().end(old)
        visit = open_visits().start(upload)
        st.session_state.update(visit=visit, old_visit=visit, showing="Your files")
        st.session_state.pop("handled", None)
        st.session_state.pop("group", None)
        explain(visit)
        go_to_cases()
    if visit is not None and st.button("See the cases", type="primary"):
        go_to_cases()


def outcome(upload: Upload) -> str:
    return f"**{upload.matched}** payments match, and **{len(upload.cases)}** don't."


def go_to_cases() -> None:
    st.session_state.update(go_to="Cases", showing="Your files")
    st.rerun()


def explain(visit: Visit) -> None:
    before = visit.ai_cases
    used: int = st.session_state.get("ai_cases", 0)
    with st.status("Looking for the causes…", expanded=True) as status:
        bar = st.progress(0.0)
        said = st.empty()
        steps = explain_all(
            visit, the_model(), the_allowance(), AI_CASES_A_VISITOR - used
        )
        for step in steps:
            # Counted at every step, because leaving the screen ends this at once.
            st.session_state["ai_cases"] = used + visit.ai_cases - before
            bar.progress(step.done / step.total)
            if step.case_id is not None:
                who = "The AI is looking up records" if step.with_ai else "Plain rules"
                said.write(f"{who} for {step.case_id}. {step.done} done so far.")
        said.write(f"{len(visit.ended)} of {len(visit.upload.cases)} looked at.")
        status.update(label="Done", state="complete", expanded=False)


def show_progress() -> None:
    """What was done with the visitor's files, above the list of their cases."""
    visit: Visit = st.session_state["visit"]
    st.write(outcome(visit.upload))
    if visit.stopped:
        st.caption(visit.stopped)
    elif visit.left and st.button("Go on with the rest"):
        explain(visit)
        st.rerun()
