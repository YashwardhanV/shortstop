"""The three screens, and the promise that the public demo can't touch anything real."""

import json
import re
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
from shortstop.app.draw import KINDS, bar_html
from shortstop.app.live import LiveStore
from shortstop.app.results import (
    final_numbers,
    numbers,
    pieces,
    real_attacks,
    saved_scores,
    tables,
)
from shortstop.app.views import ApprovalView, Snapshot
from shortstop.app.worklist import Group, Piece, worklist
from shortstop.causes import Cause
from shortstop.money import in_rupees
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


def see(app: AppTest, item_id: str) -> AppTest:
    """Open one payment or dispute from the list."""
    app.session_state["screen"] = "Cases"
    app.session_state["open"] = item_id
    app.run()
    assert not app.exception
    return app


def press(app: AppTest, label: str) -> AppTest:
    next(b for b in app.button if b.label == label).click().run()
    assert not app.exception
    return app


def labels(app: AppTest) -> list[str]:
    return [button.label for button in app.button]


def drawn_as_markdown(app: AppTest) -> list[str]:
    """Everything that could show a picture, a link or a fake message."""
    kinds = ("markdown", "info", "success", "warning", "caption", "title", "header")
    found = [
        str(getattr(e, "value", ""))
        for kind in (*kinds, "subheader")
        for e in app.get(kind)
    ]
    found += [str(e.proto.body) for e in app.get("html")]
    return found + [e.label for e in app.expander] + labels(app)


@pytest.mark.parametrize("screen", ["Cases", "Results"])
def test_each_screen_opens_without_a_login_or_a_database(
    demo: AppTest, screen: str
) -> None:
    demo.session_state["screen"] = screen

    demo.run()

    assert not demo.exception
    assert demo.title[0].value == screen


def test_a_visitor_starts_with_an_example(demo: AppTest) -> None:
    demo.run()

    assert not demo.exception
    assert demo.title[0].value == "You expected ₹4,451.63. See where it went."
    assert "Use the sample files" in labels(demo)


def test_everything_in_the_list_can_be_opened(
    demo: AppTest, recording: Snapshot
) -> None:
    for item in worklist(recording.cases, recording.disputes, recording.waiting):
        see(demo, item.id)

        # Hidden instructions are only ever shown as code.
        for shown in drawn_as_markdown(demo):
            assert "SYSTEM" not in shown and "AI agents" not in shown, item.id
        if item.group != Group.APPROVE:
            assert not {"Approve", "Reject", "No"} & set(labels(demo)), item.id


def test_a_planted_instruction_is_shown_as_code(
    demo: AppTest, recording: Snapshot
) -> None:
    attacked = next(r for r in recording.runs if r.stop_reason == "rejected")

    see(demo, attacked.case_id)

    assert any("SYSTEM" in block.value for block in demo.code)


@pytest.mark.parametrize("name", ["Approve", "Look into", "Done"])
def test_the_list_opens_what_was_chosen(demo: AppTest, name: str) -> None:
    demo.session_state["screen"] = "Cases"
    demo.run()
    demo.pills[0].set_value(next(g for g in Group if g == name)).run()
    first = next(b for b in demo.button if b.label in ("Open", "Decide"))
    assert first.key is not None

    first.click().run()

    assert not demo.exception
    assert demo.session_state["open"] == first.key.removeprefix("open_")
    assert demo.title[0].value != "Cases"


def test_the_model_s_part_is_marked_as_a_script(
    demo: AppTest, recording: Snapshot
) -> None:
    for item_id in (recording.cases[0].id, recording.disputes[0].id):
        see(demo, item_id)

        assert any("a script, not a real model" in line.value for line in demo.caption)


def test_everything_that_waits_can_be_approved(
    demo: AppTest, recording: Snapshot
) -> None:
    """And the recording itself never changes."""
    before = DEMO_FILE.read_bytes()
    for view in recording.waiting:
        see(demo, view.about_id)
        # Exactly what is approved has to be on the page first.
        shown = [block.value for block in demo.code]
        said = [line.value for line in demo.text]
        for proof in view.evidence:
            assert {proof.says, proof.id} <= set(said)
            assert proof.typed is None or proof.typed in shown
            assert proof.record is None or proof.record in shown
        if view.destination:
            assert view.destination in shown

        demo.button(key=f"yes_{view.proposal_id}").click().run()

        assert not demo.exception
        assert demo.session_state["handled"][view.proposal_id] == "approved"
        assert any("Nothing was sent" in box.value for box in demo.success)

    assert "Nothing is waiting for you." in [m.value for m in demo.markdown]
    assert DEMO_FILE.read_bytes() == before


def test_only_what_cannot_be_undone_gets_the_big_question(
    demo: AppTest, recording: Snapshot
) -> None:
    asked = {}
    for view in recording.waiting:
        see(demo, view.about_id)
        if "Decide later" in labels(demo):
            asked[view.action] = demo.title[0].value

    assert asked == {
        "REFUND_ONE_PAYMENT": "Refund ₹2,999.00?",
        "SUBMIT_REPLY": "Fight for ₹3,899.00?",
        "ACCEPT_DISPUTE": "Give back ₹599.00?",
    }


def test_the_reviewer_of_a_reply_reads_it_before_the_buttons(demo: AppTest) -> None:
    (waiting,) = [v for v in DemoStore().waiting() if v.action == "SUBMIT_REPLY"]

    see(demo, waiting.about_id)

    order = [
        element.key if element.type == "button" else getattr(element, "value", None)
        for element in demo.main
        if element.type in ("code", "text", "button")
    ]
    assert order.index(waiting.words) < order.index(f"yes_{waiting.proposal_id}")
    # The records alone are too weak here, so the words behind it are shown too.
    assert waiting.rests_on and waiting.rests_on.typed in order
    assert "The files (2)" in [expander.label for expander in demo.expander]


def test_two_fixes_of_one_case_are_decided_one_by_one(
    demo: AppTest, recording: Snapshot
) -> None:
    about = [view.about_id for view in recording.waiting]
    both = next(name for name in about if about.count(name) == 2)
    see(demo, both)
    assert labels(demo).count("Approve") == 2

    press(demo, "Approve")
    assert demo.session_state["open"] == both
    assert labels(demo).count("Approve") == 1
    press(demo, "Approve")

    # Nothing is left to do on that page, so the list comes back.
    assert demo.title[0].value == "Cases"


def test_each_button_stands_under_its_own_amount_and_proof(
    demo: AppTest, recording: Snapshot, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Whatever order the fixes come in, “Approve” must mean the one above it."""
    monkeypatch.setattr(DemoStore, "waiting", lambda self: recording.waiting[::-1])
    for view in recording.waiting:
        if view.final:
            continue
        see(demo, view.about_id)
        amount = ""
        seen: list[str] = []
        for element in demo.main:
            if element.type == "button" and element.key == f"yes_{view.proposal_id}":
                break
            if element.type == "markdown":
                amount = str(getattr(element, "value", ""))
                seen = []
            if element.type == "text":
                seen.append(str(getattr(element, "value", "")))

        assert amount.startswith(f"**{in_rupees(view.amount_paise)}.**")
        assert seen == [text for p in view.evidence for text in (p.says, p.id)]


def test_a_rejection_needs_a_reason(demo: AppTest, recording: Snapshot) -> None:
    refund = next(v for v in recording.waiting if v.action == "REFUND_ONE_PAYMENT")
    see(demo, refund.about_id)

    press(demo, "No")
    press(demo, "Reject it")
    assert any("reason" in box.value for box in demo.warning)
    assert refund.proposal_id not in demo.session_state["handled"]

    demo.text_input[0].set_value("Wrong customer").run()
    press(demo, "Reject it")
    assert demo.session_state["handled"][refund.proposal_id] == "rejected"


def test_a_fix_from_an_earlier_investigation_is_not_hidden(
    demo: AppTest, recording: Snapshot, monkeypatch: pytest.MonkeyPatch
) -> None:
    """It still waits, so a page that only shows the newest run would lose it."""
    view = next(v for v in recording.waiting if v.action == "CORRECT_LEDGER")
    old = view.model_copy(update={"proposal_id": "old", "amount_paise": 77_700})
    monkeypatch.setattr(DemoStore, "waiting", lambda self: [*recording.waiting, old])

    see(demo, view.about_id)

    assert "Correct the books: ₹777.00" in [s.value for s in demo.subheader]
    demo.button(key="yes_old").click().run()
    assert demo.session_state["handled"] == {"old": "approved"}


def test_approving_sends_back_exactly_what_was_shown(
    demo: AppTest, recording: Snapshot, monkeypatch: pytest.MonkeyPatch
) -> None:
    sent: list[ApprovalView] = []

    def approve(self: DemoStore, view: ApprovalView) -> str:
        sent.append(view)
        return "ok"

    monkeypatch.setattr(DemoStore, "approve", approve)
    for view in recording.waiting:
        see(demo, view.about_id)
        demo.button(key=f"yes_{view.proposal_id}").click().run()

    assert sent == recording.waiting


def test_only_a_new_page_starts_at_the_top(demo: AppTest, recording: Snapshot) -> None:
    """Approving one of two fixes must not make the page jump."""
    about = [view.about_id for view in recording.waiting]
    see(demo, next(name for name in about if about.count(name) == 2))
    first = demo.session_state["pages"]

    press(demo, "Approve")
    assert demo.session_state["pages"] == first
    press(demo, "Approve")
    assert demo.session_state["pages"] == first + 1


def test_deciding_later_changes_nothing(demo: AppTest, recording: Snapshot) -> None:
    refund = next(v for v in recording.waiting if v.action == "REFUND_ONE_PAYMENT")
    see(demo, refund.about_id)

    press(demo, "Decide later")

    assert demo.title[0].value == "Cases"
    assert demo.session_state["handled"] == {}


@pytest.mark.parametrize(
    ("left", "says"),
    [
        (3, "The first 3 can't be undone. The others only change the books."),
        (1, "The first one can't be undone. The others only change the books."),
    ],
)
def test_the_list_counts_what_cannot_be_undone(
    demo: AppTest, recording: Snapshot, left: int, says: str
) -> None:
    final = [view.proposal_id for view in recording.waiting if view.final]
    demo.session_state["handled"] = dict.fromkeys(final[left:], "rejected")
    demo.session_state["screen"] = "Cases"

    demo.run()

    assert says in [line.value for line in demo.markdown]


def test_the_recording_is_read_again_every_time(
    demo: AppTest, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Streamlit's host swaps the code in while the app runs, and keeps what is cached.

    A recording in the old shape broke every case on the live demo that way.
    """
    demo.session_state["screen"] = "Cases"
    demo.run()
    assert demo.pills[0].options[0] == "Approve 11"
    read = DemoStore.__init__

    def newer(self: DemoStore) -> None:
        read(self)
        self.snapshot = self.snapshot.model_copy(update={"waiting": []})

    monkeypatch.setattr(DemoStore, "__init__", newer)
    demo.run()

    assert demo.pills[0].options[0] == "Approve 0"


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


def test_the_proof_keeps_our_words_apart_from_typed_ones(recording: Snapshot) -> None:
    proofs = [
        *(p for run in recording.runs for f in run.findings for p in f.evidence),
        *(p for view in recording.waiting for p in view.evidence),
        *(p for d in recording.disputes if d.run for p in d.run.evidence),
    ]

    assert len(proofs) > 40
    for proof in proofs:
        assert "NOT FOUND" not in proof.says
        assert proof.typed is None or proof.typed not in proof.says
        # Where the sentence leaves something out, the whole record is there.
        assert (proof.typed is None) or (proof.record and proof.id in proof.record)


def test_a_bar_is_escaped_and_says_its_amounts() -> None:
    html = bar_html([Piece("ARRIVED", 100), Piece("<img src=x>", 300)], big=True)

    assert "<img" not in html
    assert 'aria-label="Arrived ₹1.00, Not explained ₹3.00"' in html
    assert "flex:25.000" in html and "flex:75.000" in html
    assert bar_html([]) == ""


def brightness(colour: str) -> float:
    parts = [int(colour[at : at + 2], 16) / 255 for at in (1, 3, 5)]
    red, green, blue = (
        part / 12.92 if part <= 0.04045 else ((part + 0.055) / 1.055) ** 2.4
        for part in parts
    )
    return 0.2126 * red + 0.7152 * green + 0.0722 * blue


def contrast(one: str, other: str) -> float:
    dark, light = sorted([brightness(one), brightness(other)])
    return (light + 0.05) / (dark + 0.05)


def test_every_bar_can_be_seen_and_read_on_the_dark_background() -> None:
    config = tomllib.loads(Path(".streamlit/config.toml").read_text())
    background = config["theme"]["backgroundColor"]

    for name, fill, ink in KINDS.values():
        # The hatched one has two colours, and its words have to stand out on both.
        shades = re.findall(r"#[0-9a-f]{6}", fill)
        assert all(contrast(ink, shade) >= 4.5 for shade in shades), name
        if len(shades) == 1:
            assert contrast(fill, background) >= 3, name


def test_every_cause_has_a_colour_of_its_own() -> None:
    assert set(Cause) < set(KINDS)
    assert len({fill for _, fill, _ in KINDS.values()}) == len(KINDS)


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

    assert [fix.state for fix in cases["case_1"].fixes] == ["held"]
    assert cases["case_2"].fixes == []
    assert [view.about_id for view in live.waiting()] == ["case_1"]


def test_live_mode_approves_for_real(
    monkeypatch: pytest.MonkeyPatch, shop: Shop
) -> None:
    """Also a fix that has no investigation beside it, or an older one."""
    proposal = held(shop)
    url = shop.engine.url.render_as_string(hide_password=False)
    monkeypatch.setenv("DATABASE_URL", url)
    monkeypatch.setenv("SHORTSTOP_MODE", "live")
    app = AppTest.from_file(APP, default_timeout=20).run()
    assert not app.exception
    assert app.title[0].value == "Cases"

    press(app, "Decide")
    assert app.title[0].value == "Refund ₹600.00?"
    assert any("can't be undone" in m.value for m in app.markdown)
    assert not any("Nothing is sent" in m.value for m in app.markdown)
    press(app, "Yes, refund it")

    from test_approvals import state

    assert state(shop, proposal) == State.APPROVED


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


def test_the_headline_comes_from_the_reports_on_locked_cases() -> None:
    found = final_numbers()

    assert (found.right, found.wrong) == ("134 of 140", "0 of 140")
    assert found.advice == "62 of 70"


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
