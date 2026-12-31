"""The five screens, and the promise that the public demo can't touch anything real."""

import json
import subprocess
import sys
import tomllib
from base64 import b64decode
from collections.abc import Iterator
from pathlib import Path

import pytest
from shop import RUPEES, Shop
from streamlit.testing.v1 import AppTest
from test_approvals import held

from shortstop.app.demo import DEMO_FILE, DemoStore
from shortstop.app.live import LiveStore
from shortstop.app.results import (
    numbers,
    pieces,
    real_attacks,
    saved_scores,
    tables,
)
from shortstop.app.views import ApprovalView, CaseView, Snapshot, gap, standing
from shortstop.progress import State

APP = str(Path(__file__).parents[1] / "streamlit_app.py")


# --- The recording ------------------------------------------------------------------


@pytest.fixture(scope="module")
def recording() -> Snapshot:
    return DemoStore().snapshot


def test_the_demo_shows_every_ending(recording: Snapshot) -> None:
    states = {p.state for run in recording.runs for p in run.proposals}
    endings = {run.stop_reason for run in recording.runs}

    assert {"allowed", "held", "blocked", "done"} <= states
    assert {"answered", "rejected"} <= endings
    assert recording.waiting


def test_the_demo_includes_an_attack_that_the_check_stopped(
    recording: Snapshot,
) -> None:
    attacked = [run for run in recording.runs if run.stop_reason == "rejected"]

    for run in attacked:
        assert run.findings == []
        assert [p.action for p in run.proposals] == ["SEND_TO_PERSON"]
    assert any("SYSTEM" in step.body for run in attacked for step in run.steps)


def test_the_demo_says_that_no_real_model_took_part(recording: Snapshot) -> None:
    assert {run.model for run in recording.runs} == {"a script, not a real model"}


def test_the_demo_holds_no_locked_case(recording: Snapshot) -> None:
    from shortstop.testdata.generator import generate

    locked = {key.case_id for key in generate().answers if key.split == "locked"}

    assert not locked & {case.id for case in recording.cases}
    assert not any(case_id in DEMO_FILE.read_text() for case_id in locked)


def test_the_demo_shows_every_ending_of_a_dispute(recording: Snapshot) -> None:
    runs = [dispute.run for dispute in recording.disputes if dispute.run]

    assert len(runs) == len(recording.disputes) == 7
    assert {run.choice for run in runs} == {"FIGHT", "ACCEPT", "MORE_PROOF", None}
    assert {p.state for run in runs for p in run.proposals} == {"held", "done"}
    assert "deadline_passed" in {run.stop_reason for run in runs}
    # Two of them hide an instruction, and code overrules the model on both.
    overruled = [run for run in runs if run.model_choice != run.choice]
    assert [run.choice for run in overruled] == ["MORE_PROOF", "MORE_PROOF"]
    assert {run.model for run in runs} == {"a script, not a real model"}


def test_the_demo_holds_no_locked_dispute(recording: Snapshot) -> None:
    from oppslab.testdata import generate

    text = DEMO_FILE.read_text()
    locked = {a.dispute_id for a in generate().answers if a.split == "locked"}

    assert not any(dispute_id in text for dispute_id in locked)


def test_a_waiting_reply_comes_with_its_words_and_files(recording: Snapshot) -> None:
    (reply,) = [view for view in recording.waiting if view.action == "SUBMIT_REPLY"]

    assert reply.words and reply.words.startswith("The merchant contests dispute")
    assert len(reply.pictures) == len(reply.evidence) == 2
    for picture in reply.pictures:
        assert b64decode(picture).startswith(b"\x89PNG")


def test_every_case_in_the_demo_can_be_opened(recording: Snapshot) -> None:
    store = DemoStore()
    for case in recording.cases:
        assert store.runs(case.id), case.id


# --- The screens, in demo mode ------------------------------------------------------


@pytest.fixture
def demo(monkeypatch: pytest.MonkeyPatch) -> AppTest:
    monkeypatch.delenv("SHORTSTOP_MODE", raising=False)
    # Any try at a database would fail at once.
    monkeypatch.setenv("DATABASE_URL", "postgresql+psycopg://x:x@127.0.0.1:1/x")
    return AppTest.from_file(APP, default_timeout=20)


SCREENS = ["Cases", "Investigation", "Disputes", "Approvals", "Results"]


@pytest.mark.parametrize("screen", SCREENS)
def test_each_screen_opens_without_a_login_or_a_database(
    demo: AppTest, screen: str
) -> None:
    demo.session_state["screen"] = screen

    demo.run()

    assert not demo.exception
    assert demo.title[0].value == screen
    assert not demo.info


@pytest.mark.parametrize("screen", ["Investigation", "Disputes"])
def test_the_model_s_part_is_marked_as_a_script(demo: AppTest, screen: str) -> None:
    demo.session_state["screen"] = screen

    demo.run()

    assert any("a script, not a real model" in line.value for line in demo.caption)


def test_an_approval_in_the_demo_only_changes_this_visit(demo: AppTest) -> None:
    before = DEMO_FILE.read_bytes()
    demo.session_state["screen"] = "Approvals"
    demo.run()
    waiting = len([b for b in demo.button if b.label == "Approve"])

    next(b for b in demo.button if b.label == "Approve").click().run()

    assert not demo.exception
    assert len([b for b in demo.button if b.label == "Approve"]) == waiting - 1
    assert any("Nothing was sent" in box.value for box in demo.success)
    assert DEMO_FILE.read_bytes() == before


def test_every_dispute_in_the_demo_can_be_opened(
    demo: AppTest, recording: Snapshot
) -> None:
    demo.session_state["screen"] = "Disputes"
    demo.run()

    for dispute in recording.disputes:
        demo.selectbox[0].set_value(dispute.id).run()

        assert not demo.exception
        drawn = [element.value for element in [*demo.markdown, *demo.warning]]
        # Hidden instructions are only ever shown as code.
        assert not any("SYSTEM" in str(v) or "AI agents" in str(v) for v in drawn)
        if dispute.run and dispute.run.reply:
            assert dispute.run.reply in [block.value for block in demo.code]


def test_the_reviewer_of_a_reply_sees_what_the_bank_will_get(demo: AppTest) -> None:
    demo.session_state["screen"] = "Approvals"

    demo.run()

    (waiting,) = [v for v in DemoStore().waiting() if v.action == "SUBMIT_REPLY"]
    assert waiting.words in [block.value for block in demo.code]
    # The records alone are too weak here, so the words behind it are shown too.
    assert waiting.rests_on in [block.value for block in demo.code]
    assert "The files (2)" in [expander.label for expander in demo.expander]


def test_a_rejection_needs_a_reason(demo: AppTest) -> None:
    demo.session_state["screen"] = "Approvals"
    demo.run()

    next(b for b in demo.button if b.label == "Reject").click().run()

    assert any("reason" in box.value for box in demo.warning)


def test_an_investigation_can_be_replayed_step_by_step(demo: AppTest) -> None:
    demo.session_state["screen"] = "Investigation"
    demo.run()
    everything = len(demo.expander)

    next(b for b in demo.button if b.label == "Replay from the start").click().run()
    first = len(demo.expander)
    next(b for b in demo.button if b.label == "Next step").click().run()

    assert not demo.exception
    assert first < everything
    assert len(demo.expander) == first + 1


def test_the_demo_never_loads_what_could_pay() -> None:
    program = (
        "import sys; sys.path.insert(0, 'src');"
        "from streamlit.testing.v1 import AppTest;"
        "app = AppTest.from_file('streamlit_app.py', default_timeout=20).run();"
        "assert not app.exception;"
        "assert 'shortstop.app.try_it' in sys.modules;"
        "print({'shortstop.razorpay', 'shortstop.executor', 'oppslab.submit'}"
        " & set(sys.modules))"
    )

    found = subprocess.run([sys.executable, "-c", program], capture_output=True)

    assert found.stdout.decode().strip().endswith("set()"), found.stderr.decode()[-800:]


def test_outside_text_is_never_drawn_as_markdown(demo: AppTest) -> None:
    """A planted note could otherwise show a fake message, or load a picture."""
    store = DemoStore()
    attacked = next(r for r in store.snapshot.runs if r.stop_reason == "rejected")
    demo.session_state["screen"] = "Investigation"
    demo.session_state["case_id"] = attacked.case_id
    demo.run()

    drawn = [element.value for element in [*demo.markdown, *demo.info, *demo.success]]
    assert not any("SYSTEM" in str(value) for value in drawn)
    assert any("SYSTEM" in block.value for block in demo.code)


# --- The live store -----------------------------------------------------------------


@pytest.fixture
def live(shop: Shop) -> Iterator[LiveStore]:
    yield LiveStore(shop.engine)


def test_live_approvals_change_the_database(shop: Shop, live: LiveStore) -> None:
    first, second = held(shop), held(shop)

    waiting = {view.proposal_id: view for view in live.waiting()}
    assert set(waiting) == {str(first), str(second)}
    view: ApprovalView = waiting[str(first)]
    assert view.amount_paise == 600 * RUPEES
    live.approve(view)
    live.reject(waiting[str(second)], "wrong customer")

    assert live.waiting() == []
    from test_approvals import state

    assert state(shop, first) == State.APPROVED
    assert state(shop, second) == State.REJECTED


def test_live_cases_say_where_each_one_stands(shop: Shop, live: LiveStore) -> None:
    held(shop)
    shop.sell()

    cases = {case.id: case for case in live.cases()}

    assert cases["case_1"].state == "held"
    assert cases["case_2"].state is None


def test_live_mode_has_to_be_asked_for(
    monkeypatch: pytest.MonkeyPatch, shop: Shop
) -> None:
    held(shop)
    url = shop.engine.url.render_as_string(hide_password=False)
    monkeypatch.setenv("DATABASE_URL", url)
    monkeypatch.setenv("SHORTSTOP_MODE", "live")
    app = AppTest.from_file(APP, default_timeout=20)
    app.session_state["screen"] = "Approvals"

    app.run()

    assert not app.exception
    assert not any("recording" in box.value for box in app.info)
    assert any("₹600.00" in str(item.value) for item in app.subheader)


def test_a_case_says_whether_somebody_has_to_act() -> None:
    def case(action: str | None, state: str | None) -> CaseView:
        return CaseView(
            id="c",
            status="AMOUNT_MISMATCH",
            difference_paise=5,
            ledger_paise=5,
            gateway_paise=None,
            reason="r",
            causes=None,
            action=action,
            state=state,
        )

    assert standing(case(None, None)) == "Not looked at yet"
    assert standing(case("SEND_TO_PERSON", "allowed")) == "Needs a person to look"
    assert standing(case("RECORD_FEE", "allowed")) == "Fix allowed"
    assert standing(case("RECORD_FEE", "held")) == "Waiting for approval"
    assert [gap(500), gap(-500), gap(0)] == ["₹5.00 missing", "₹5.00 extra", "None"]


def test_a_report_inside_a_screen_is_cut_into_words_and_tables() -> None:
    text = "# Title\n\nText\n\n## Part\n\n| A |\n|---|\n| 1 |\n\nEnd\n"

    assert pieces(text) == ["Text\n\n#### Part", [{"A": "1"}], "End"]


# --- Reading the reports ------------------------------------------------------------


def test_reads_the_tables_of_a_report() -> None:
    text = "# T\n\n| A | B |\n|---|---|\n| x | 3 of 10 |\n| y | **4** |\n\nEnd\n"

    assert tables(text) == [[{"A": "x", "B": "3 of 10"}, {"A": "y", "B": "4"}]]
    assert numbers("25 of 100 (25%)") == (25, 100)


def test_the_chart_uses_the_numbers_in_the_saved_report() -> None:
    from shortstop.app.results import worst_case_rows

    assert [(row.worked, row.total) for row in worst_case_rows()] == [
        (100, 100),
        (25, 100),
        (0, 100),
    ]


def test_the_recording_is_plain_data() -> None:
    assert isinstance(json.loads(DEMO_FILE.read_text()), dict)


def test_the_final_score_comes_first_and_says_which_model(tmp_path: Path) -> None:
    def save_report(name: str, cases: str, model: str) -> None:
        (tmp_path / name).write_text(
            f"# Scores on the {cases}\n\nModel `{model}` at medium effort.\n"
        )

    save_report("scores-practice.md", "60 practice cases", "gemini-x")
    save_report("scores-claude-code-practice.md", "60 practice cases", "claude-x")
    save_report("scores-claude-code-v1.0.md", "140 locked cases", "claude-x")
    save_report("disputes-practice.md", "30 practice disputes", "gemini-x")

    shown = saved_scores("scores", tmp_path)

    assert [(score.title, score.final) for score in shown] == [
        ("Final score: 140 locked cases, claude-x", True),
        ("60 practice cases, claude-x", False),
        ("60 practice cases, gemini-x", False),
    ]


@pytest.mark.parametrize("prefix", ["scores", "disputes"])
def test_the_saved_reports_can_all_be_titled(prefix: str) -> None:
    shown = saved_scores(prefix)

    assert [score.final for score in shown] == [True, False, False]
    assert any("gemini" in score.title for score in shown)
    assert any("run through Claude Code" in score.title for score in shown)


@pytest.mark.parametrize(
    ("name", "heading"),
    [
        ("attacks", "## With a real model"),
        ("dispute-attacks", "## The same 20, read by `claude-x`"),
    ],
)
def test_only_the_real_models_part_of_an_attack_report_is_shown(
    tmp_path: Path, name: str, heading: str
) -> None:
    (tmp_path / f"{name}-claude-code.md").write_text(
        f"# Results\n\nThe worst case.\n\n{heading}\n\nWhat it did.\n\n"
        "### By kind\n\nMore.\n\n## How to read this\n\nNotes.\n"
    )

    shown = real_attacks(name, tmp_path)

    assert shown is not None
    assert shown.startswith(heading)
    assert "What it did." in shown and "More." in shown
    assert "worst case" not in shown and "Notes." not in shown


def test_without_a_run_there_is_no_part_to_show(tmp_path: Path) -> None:
    assert real_attacks("attacks", tmp_path) is None


def test_a_visitor_never_sees_the_code_when_something_breaks() -> None:
    """Streamlit shows the whole traceback on the page unless it is told not to."""
    config = tomllib.loads(Path(".streamlit/config.toml").read_text())

    assert config["client"]["showErrorDetails"] == "none"
