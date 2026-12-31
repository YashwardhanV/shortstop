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
from shortstop.visits import Allowance, Visits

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


def test_one_press_runs_the_sample_from_start_to_finish(
    monkeypatch: pytest.MonkeyPatch, visits: Visits
) -> None:
    app = open_app(monkeypatch, visits, ScriptedModel(*[answer() for _ in range(4)]))
    assert app.title[0].value == "Try it"

    press(app, "Use the sample files")

    (table,) = app.dataframe
    found_by = list(table.value["Found by"])
    assert (found_by.count("Plain rules"), found_by.count("AI agent")) == (3, 4)
    assert "real customers' data" in said(app)


def test_without_a_key_the_rules_still_work_and_it_says_so(
    monkeypatch: pytest.MonkeyPatch, visits: Visits
) -> None:
    app = open_app(monkeypatch, visits, None)

    press(app, "Use the sample files")

    assert list(app.dataframe[0].value["Found by"]).count("Nobody yet") == 4
    assert "isn't switched on" in said(app)


def test_the_other_screens_show_the_visitor_s_files_or_the_example(
    monkeypatch: pytest.MonkeyPatch, visits: Visits
) -> None:
    app = open_app(monkeypatch, visits, None)
    press(app, "Use the sample files")

    app.session_state["go_to"] = "Cases"
    app.run()
    mine = len(app.dataframe[0].value)
    app.session_state["showing"] = "Example cases"
    for screen in ("Investigation", "Approvals", "Disputes", "Results", "Cases"):
        app.session_state["go_to"] = screen
        app.run()
        assert not app.exception, screen

    assert (mine, len(app.dataframe[0].value)) == (7, 25)


def test_an_approval_of_a_visitor_is_real_but_sends_nothing(
    monkeypatch: pytest.MonkeyPatch, visits: Visits
) -> None:
    app = open_app(monkeypatch, visits, None)
    press(app, "Use the sample files")

    press(app, "1 fix is waiting for your approval")
    assert app.title[0].value == "Approvals"
    press(app, "Approve")

    assert any("Nothing is sent" in box.value for box in app.success)
    (visit,) = visits.open.values()
    states = [c.state for c in try_it.VisitStore(visit.engine).cases()]
    assert states.count("approved") == 1


def test_files_that_are_gone_bring_back_the_example(
    monkeypatch: pytest.MonkeyPatch, visits: Visits
) -> None:
    app = open_app(monkeypatch, visits, None)
    press(app, "Use the sample files")
    visits.end(next(iter(visits.open.values())))

    app.session_state["go_to"] = "Cases"
    app.run()

    assert not app.exception
    assert "deleted" in app.warning[0].value
    assert len(app.dataframe[0].value) == 25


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

    app = AppTest.from_file(APP, default_timeout=60).run()

    assert app.title[0].value == "Cases"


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
