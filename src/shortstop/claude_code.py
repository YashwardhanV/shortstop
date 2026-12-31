"""Claude behind the agent's model interface, run through the Claude Code program.

This is for scoring only, on one's own machine with one's own Claude subscription. It
starts the unmodified program with its own login and never touches that login itself.
For other people, or for a product, an API key is the right way.

Claude gets the same instructions and the same case file as any other model, and nothing
else: no tools, no settings, no project files and an empty folder. So it can't look up
an answer. It has no tools to call, so it writes its choice as JSON.
"""

import json
import os
import subprocess
import tempfile
from collections.abc import Callable, Sequence
from typing import Any
from uuid import uuid4

from langchain_core.exceptions import ModelAPIError, ModelTimeoutError
from langchain_core.messages import (
    AIMessage,
    BaseMessage,
    SystemMessage,
    ToolMessage,
)
from langchain_core.utils.function_calling import convert_to_openai_tool

from shortstop.investigator import OutOfQuotaError, Price

# Dollars per million tokens through the API. A subscription doesn't pay these, but the
# limit on each run and the reports go by them.
PRICES = {
    "haiku": ("0.10", "0.50"),
    "sonnet": ("2", "10"),
    "opus": ("4", "20"),
}
# The owner needs the rest of the limit for their own work.
STOP_AT = 0.8

# Claude Code would bill an API key instead of using the subscription. The others lead
# to the project or to its database.
KEPT_BACK = {
    "ANTHROPIC_API_KEY",
    "GEMINI_API_KEY",
    "DATABASE_URL",
    "AGENT_DATABASE_URL",
    "CLAUDE_ADDITIONAL_DIRECTORIES",
    "CLAUDE_CODE_ADDITIONAL_DIRECTORIES_CLAUDE_MD",
    "PWD",
    "OLDPWD",
    "VIRTUAL_ENV",
}

FORMS = """

You can't look anything up. Everything there is stands in the conversation. The tools \
below are forms to fill in. Answer with exactly one JSON object and nothing else:
{"tool": "<name of the form>", "args": {<its fields>}}

The forms:
"""

SEVERAL_FORMS = """

You can't look anything up. Everything there is stands in the conversation. The tools \
below are forms to fill in. Answer with JSON objects in this form and nothing else, \
one line for each time that you fill one in:
{"tool": "<name of the form>", "args": {<its fields>}}

The forms:
"""

LOOKUPS = """

You have no tools of your own. Ask for the ones below in your answer. Somebody runs \
them and adds the results to the conversation. Answer with JSON objects in this form \
and nothing else, one line for each tool that you ask for. Never write a result \
yourself:
{"tool": "<name of the tool>", "args": {<its fields>}}

The tools:
"""


class ClaudeCodeModel:
    def __init__(self, model: str, effort: str, program: str = "claude") -> None:
        if model not in PRICES:
            raise ValueError(f"choose one of {', '.join(PRICES)}, and not {model}")
        self.model, self.effort, self.program = model, effort, program
        self.name = f"{model}, run through Claude Code"
        self.price = Price(*PRICES[model])
        # How much of the plan's limits is used, from 0 to 1, after the last reply.
        self.used: dict[str, float] = {}

    def reply(
        self,
        messages: Sequence[BaseMessage],
        tools: Sequence[Callable[..., Any] | type],
        seconds: float,
    ) -> AIMessage:
        fullest = max(self.used.values(), default=0)
        if fullest >= STOP_AT:
            raise OutOfQuotaError(
                f"{fullest:.0%} of the Claude plan's limit is used, and the rest is "
                "left for you."
            )
        rules = "\n\n".join(m.text for m in messages if isinstance(m, SystemMessage))
        lines = self.run(rules + how_to_answer(tools), told(messages), seconds)

        for line in lines:
            match line.get("type"), line.get("subtype"):
                case "system", "init":
                    if line["tools"] or line["mcp_servers"]:
                        found = [*line["tools"], *map(str, line["mcp_servers"])]
                        raise PermissionError(f"Claude had tools: {found}")
                    self.name = f"{line['model']}, run through Claude Code"
                case "rate_limit_event", _:
                    self.note(line["rate_limit_info"])
        (result,) = [line for line in lines if line.get("type") == "result"]
        if result["is_error"]:
            raise ModelAPIError(str(result.get("result"))[:200])
        usage = result["usage"]
        read = sum(
            usage[name]
            for name in (
                "input_tokens",
                "cache_creation_input_tokens",
                "cache_read_input_tokens",
            )
        )
        written = usage["output_tokens"]
        return AIMessage(
            content=result["result"],
            tool_calls=filled_in(result["result"]),
            usage_metadata={
                "input_tokens": read,
                "output_tokens": written,
                "total_tokens": read + written,
            },
        )

    def run(self, rules: str, conversation: str, seconds: float) -> list[Any]:
        command = [
            self.program,
            "--print",
            *("--model", self.model, "--effort", self.effort),
            *("--system-prompt", rules),
            *("--tools", "", "--setting-sources", ""),
            "--strict-mcp-config",
            "--safe-mode",
            "--disable-slash-commands",
            "--no-session-persistence",
            *("--output-format", "stream-json", "--verbose"),
        ]
        env = {k: v for k, v in os.environ.items() if k not in KEPT_BACK}
        with tempfile.TemporaryDirectory(prefix="empty-") as empty:
            try:
                done = subprocess.run(
                    command,
                    input=conversation,
                    capture_output=True,
                    text=True,
                    timeout=seconds,
                    cwd=empty,
                    env=env,
                )
            except subprocess.TimeoutExpired:
                raise ModelTimeoutError("Claude Code took too long") from None
        lines = [json.loads(x) for x in done.stdout.splitlines() if x.startswith("{")]
        if not any(line.get("type") == "result" for line in lines):
            raise ModelAPIError(f"Claude Code gave no result: {done.stderr[-200:]}")
        return lines

    def note(self, limits: dict[str, Any]) -> None:
        self.used = {
            name: window["utilization"]
            for name, window in limits.get("unifiedWindows", {}).items()
        }
        if limits["status"] == "rejected":
            raise OutOfQuotaError("The Claude plan's limit is used up.")


def how_to_answer(tools: Sequence[Callable[..., Any] | type]) -> str:
    """The same names, descriptions and fields that other models get as tools.

    A class is only a form to fill in. A function gives a result back. A form with
    `several` can be filled in more than once in one answer.
    """
    words = FORMS
    if any(getattr(tool, "several", False) for tool in tools):
        words = SEVERAL_FORMS
    if not all(isinstance(tool, type) for tool in tools):
        words = LOOKUPS
    return words + "\n".join(
        json.dumps(convert_to_openai_tool(tool)["function"]) for tool in tools
    )


def told(messages: Sequence[BaseMessage]) -> str:
    """The conversation so far, because every call starts from nothing."""
    parts = []
    asked: dict[str | None, str] = {}
    for message in messages:
        if isinstance(message, SystemMessage):
            continue
        if isinstance(message, AIMessage):
            asked = {
                call["id"]: json.dumps({"tool": call["name"], "args": call["args"]})
                for call in message.tool_calls
            }
            answer = "\n".join(asked.values()) or message.text
            parts.append(f"Your answer was:\n{answer}")
        elif isinstance(message, ToolMessage):
            # With several, each result has to say what it is the result of.
            to = asked.get(message.tool_call_id, "it") if len(asked) > 1 else "it"
            parts.append(f"The reply to {to}:\n{message.text}")
        else:
            parts.append(message.text)
    return "\n\n".join(parts)


def filled_in(text: str) -> list[Any]:
    """The calls in the answer, in order. None at all if any of it can't be read."""
    calls, rest = [], text
    while "{" in rest:
        rest = rest[rest.index("{") :]
        try:
            found, end = json.JSONDecoder().raw_decode(rest)
        except ValueError:
            return []
        call = one_call(found)
        if call is None:
            return []
        calls.append(call)
        rest = rest[end:]
    return calls


def one_call(found: dict[str, Any]) -> dict[str, Any] | None:
    name, args = found.get("tool"), found.get("args")
    if not isinstance(name, str) or not isinstance(args, dict):
        return None
    return {
        "name": name,
        "args": args,
        "id": f"call_{uuid4().hex}",
        "type": "tool_call",
    }
