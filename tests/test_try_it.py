"""The screen where a visitor tries it on files, as a visitor uses it."""

from collections.abc import Iterator
from pathlib import Path

import pytest
import streamlit as st
from scripted import ScriptedModel, answer
from sqlalchemy import make_url
from streamlit.testing.v1 import AppTest
from test_visits import NAME

from shortstop.app import try_it
from shortstop.config import Settings
from shortstop.gemini import GeminiModel
from shortstop.investigator import Model
from shortstop.visits import Allowance, Visit, Visits

APP = str(Path(__file__).parents[1] / "streamlit_app.py")


@pytest.fixture
def visits() -> Iterator[Visits]:
    visits = Visits(make_url(Settings().database_url), NAME)
    yield visits
    visits.close()


def open_app(
    monkeypatch: pytest.MonkeyPatch, visits: Visits, model: Model | None
) -> AppTest:
    monkeypatch.delenv("SHORTSTOP_MODE", raising=False)
    monkeypatch.setattr(try_it, "open_visits", lambda: visits)
    monkeypatch.setattr(try_it, "the_model", lambda: model)
    allowance = Allowance()
    monkeypatch.setattr(try_it, "the_allowance", lambda: allowance)
    app = AppTest.from_file(APP, default_timeout=60).run()
    assert not app.exception
    return app


def press(app: AppTest, label: str) -> AppTest:
    next(b for b in app.button if b.label == label).click().run()
    assert not app.exception
    return app


def said(app: AppTest) -> str:
    return "\n".join(str(e.value) for e in [*app.markdown, *app.caption, *app.info])


def the_visit(visits: Visits) -> Visit:
    (visit,) = visits.open.values()
    return visit


def listed(app: AppTest) -> int:
    """How many rows all the groups of the list have together."""
    return sum(int(label.rsplit(" ", 1)[1]) for label in app.pills[0].options)


def test_one_press_runs_the_sample_from_start_to_finish(
    monkeypatch: pytest.MonkeyPatch, visits: Visits
) -> None:
    app = open_app(monkeypatch, visits, ScriptedModel(*[answer() for _ in range(4)]))
    assert "real customers' data" in said(app)

    press(app, "Use the sample files")

    assert app.title[0].value == "Cases"
    assert "**7** don't" in said(app)
    assert listed(app) == 7
    solved = [ended.solved_by for ended in the_visit(visits).ended.values()]
    assert sum(name.startswith("plain rules") for name in solved) == 3
    assert len(solved) == 7


def test_without_a_key_the_rules_still_work_and_it_says_so(
    monkeypatch: pytest.MonkeyPatch, visits: Visits
) -> None:
    app = open_app(monkeypatch, visits, None)

    press(app, "Use the sample files")

    assert "Not looked at yet 4" in app.pills[0].options
    assert "isn't switched on" in said(app)


def test_the_list_shows_the_visitor_s_files_or_the_example(
    monkeypatch: pytest.MonkeyPatch, visits: Visits
) -> None:
    app = open_app(monkeypatch, visits, None)
    press(app, "Use the sample files")
    mine = listed(app)

    app.segmented_control[1].set_value("Example cases").run()
    assert not app.exception
    examples = listed(app)
    for screen in ("Results", "Start", "Cases"):
        app.session_state["go_to"] = screen
        app.run()
        assert not app.exception, screen

    assert (mine, examples, listed(app)) == (7, 32, 32)


def test_every_case_of_a_visitor_can_be_opened(
    monkeypatch: pytest.MonkeyPatch, visits: Visits
) -> None:
    app = open_app(monkeypatch, visits, None)
    press(app, "Use the sample files")

    for case in the_visit(visits).upload.cases:
        app.session_state["open"] = case.id
        app.run()

        assert not app.exception
        assert app.title[0].value != "Cases"


def test_an_approval_of_a_visitor_is_real_but_sends_nothing(
    monkeypatch: pytest.MonkeyPatch, visits: Visits
) -> None:
    app = open_app(monkeypatch, visits, None)
    press(app, "Use the sample files")

    press(app, "Open")
    press(app, "Approve")

    assert any("Nothing is sent" in box.value for box in app.success)
    cases = try_it.VisitStore(the_visit(visits).engine).cases()
    assert [f.state for c in cases for f in c.fixes].count("approved") == 1


def test_files_that_are_gone_bring_back_the_example(
    monkeypatch: pytest.MonkeyPatch, visits: Visits
) -> None:
    app = open_app(monkeypatch, visits, None)
    press(app, "Use the sample files")
    visits.end(the_visit(visits))

    app.run()

    assert not app.exception
    assert "deleted" in app.warning[0].value
    assert listed(app) == 32


def test_a_bad_file_is_explained_as_plain_text(
    monkeypatch: pytest.MonkeyPatch, visits: Visits
) -> None:
    app = open_app(monkeypatch, visits, None)

    app.session_state["files"] = (b"a,b\n1,2\n", b"![x](http://x)\n1\n")
    app.run()

    assert not app.exception
    assert "entity_id" in app.code[0].value


def test_the_real_app_has_no_such_screen(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("SHORTSTOP_MODE", "live")

    app = AppTest.from_file(APP, default_timeout=60)
    app.session_state["screen"] = "Results"
    app.run()

    assert not app.exception
    assert app.segmented_control[0].options == ["Cases", "Results"]


def test_a_key_works_as_soon_as_it_is_saved_even_with_a_space(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    secrets: dict[str, str] = {}
    monkeypatch.setattr(st, "secrets", secrets)
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    assert try_it.the_model() is None

    secrets["GEMINI_API_KEY"] = " fake-key "

    assert try_it.the_key() == "fake-key"
    assert isinstance(try_it.the_model(), GeminiModel)
    assert try_it.the_model() is try_it.the_model()


def test_without_any_secrets_the_environment_is_used(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("GEMINI_API_KEY", "from-the-environment")

    assert try_it.the_key() == "from-the-environment"
