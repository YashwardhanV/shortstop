"""The two ways to run the agents: free with Gemini, or with Claude Code.

The free mode is the default. The other one asks Claude through the Claude Code
program, on the subscription of whoever starts it.
"""

import argparse

from shortstop.claude_code import PRICES, ClaudeCodeModel
from shortstop.config import Settings
from shortstop.gemini import GeminiModel
from shortstop.investigator import Model

HOW = "set GEMINI_API_KEY first, or use --claude-code haiku"


def add_mode(parser: argparse.ArgumentParser) -> None:
    parser.add_argument(
        "--claude-code",
        choices=list(PRICES),
        help="ask this Claude model through Claude Code, on your own subscription",
    )


def chosen_model(settings: Settings, claude: str | None) -> Model | None:
    """Gemini with a key, or Claude through Claude Code. None if there is no key."""
    if claude is not None:
        return ClaudeCodeModel(claude, settings.agent_effort)
    return GeminiModel(settings) if settings.gemini_api_key else None


def report_name(start: str, real_model: bool, claude: str | None) -> str:
    """Each mode has a report of its own, so that none is written over another."""
    if not real_model:
        return f"{start}.md"
    return f"{start}-with-model.md" if claude is None else f"{start}-claude-code.md"


def workers_for(claude: str | None) -> int:
    """A free Gemini key allows about as many requests as one worker makes."""
    return 1 if claude is None else 3
