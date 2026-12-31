"""The free mode is the default, and Claude is used only when somebody asks for it."""

import argparse
import sys
from collections.abc import Callable

import pytest

import oppslab.attacks
import oppslab.pipeline
import oppslab.score_run
import shortstop.attacks.run
import shortstop.investigations
import shortstop.pipeline
import shortstop.score_run
from shortstop.claude_code import ClaudeCodeModel
from shortstop.config import Settings
from shortstop.gemini import GeminiModel
from shortstop.modes import add_mode, chosen_model, workers_for


@pytest.fixture
def with_key(monkeypatch: pytest.MonkeyPatch) -> Settings:
    monkeypatch.setenv("GEMINI_API_KEY", "fake")
    return Settings()


def test_gemini_is_the_default(with_key: Settings) -> None:
    parser = argparse.ArgumentParser()
    add_mode(parser)

    chosen = chosen_model(with_key, parser.parse_args([]).claude_code)

    assert isinstance(chosen, GeminiModel)


def test_claude_is_used_when_asked_for_even_beside_a_gemini_key(
    with_key: Settings,
) -> None:
    parser = argparse.ArgumentParser()
    add_mode(parser)

    chosen = chosen_model(
        with_key, parser.parse_args(["--claude-code", "haiku"]).claude_code
    )

    assert isinstance(chosen, ClaudeCodeModel)


def test_no_key_never_falls_back_to_the_subscription(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Nobody's plan should be used up because a key is missing."""
    monkeypatch.setenv("GEMINI_API_KEY", "")

    assert chosen_model(Settings(), None) is None


def test_only_claude_gets_several_workers() -> None:
    assert (workers_for(None), workers_for("haiku")) == (1, 3)


@pytest.mark.parametrize(
    "main",
    [
        shortstop.pipeline.main,
        shortstop.investigations.main,
        shortstop.score_run.main,
        oppslab.pipeline.main,
        oppslab.score_run.main,
        shortstop.attacks.run.main,
        oppslab.attacks.main,
    ],
)
def test_every_program_with_an_agent_has_both_modes(
    main: Callable[[], None],
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(sys, "argv", ["program", "--help"])

    with pytest.raises(SystemExit):
        main()

    assert "--claude-code" in capsys.readouterr().out
