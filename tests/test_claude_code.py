"""Claude through Claude Code: what it is given, and above all what it isn't."""

import json
import stat
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest
from langchain_core.exceptions import ModelAPIError, ModelTimeoutError
from langchain_core.messages import (
    AIMessage,
    HumanMessage,
    SystemMessage,
    ToolMessage,
)

from oppslab.agent import TOOLS
from shortstop.attacks.desk import ProposeAction
from shortstop.claude_code import ClaudeCodeModel
from shortstop.investigator import OutOfQuotaError, SubmitAnswer

ANSWER = {"tool": "CollectProof", "args": {"evidence_ids": ["rec_1"]}}

# Stands in for the real program. It writes down all it was given.
FAKE = """#!{python}
import json, os, sys, time
seen = {{"argv": sys.argv[1:], "stdin": sys.stdin.read(), "files": os.listdir("."),
        "cwd": os.getcwd(), "env": dict(os.environ)}}
json.dump(seen, open({log!r}, "w"))
time.sleep({sleep})
for line in json.load(open({script!r})):
    print(json.dumps(line))
"""


class Program:
    def __init__(self, folder: Path) -> None:
        self.folder = folder
        self.path = folder / "claude"
        self.log, self.script = folder / "log.json", folder / "script.json"
        self.says(json.dumps(ANSWER))

    def write(self, lines: list[dict[str, Any]], sleep: float = 0) -> None:
        self.script.write_text(json.dumps(lines))
        self.path.write_text(
            FAKE.format(
                python=sys.executable,
                log=str(self.log),
                script=str(self.script),
                sleep=sleep,
            )
        )
        self.path.chmod(self.path.stat().st_mode | stat.S_IEXEC)

    def says(
        self,
        text: str,
        *,
        used: float = 0.1,
        status: str = "allowed",
        is_error: bool = False,
        tools: list[str] | None = None,
        sleep: float = 0,
    ) -> None:
        windows = {
            "five_hour": {"utilization": used, "resetsAt": 1798702800},
            "seven_day": {"utilization": 0.5, "resetsAt": 1798995600},
        }
        limits = {"status": status, "unifiedWindows": windows}
        usage = {
            "input_tokens": 10,
            "cache_creation_input_tokens": 900,
            "cache_read_input_tokens": 90,
            "output_tokens": 50,
        }
        self.write(
            [
                {
                    "type": "system",
                    "subtype": "init",
                    "model": "claude-haiku-5-5",
                    "tools": tools or [],
                    "mcp_servers": [],
                },
                {"type": "rate_limit_event", "rate_limit_info": limits},
                {
                    "type": "result",
                    "is_error": is_error,
                    "result": text,
                    "usage": usage,
                },
            ],
            sleep,
        )

    @property
    def seen(self) -> dict[str, Any]:
        found: dict[str, Any] = json.loads(self.log.read_text())
        return found


@pytest.fixture
def program(tmp_path: Path) -> Program:
    return Program(tmp_path)


@pytest.fixture
def claude(program: Program) -> ClaudeCodeModel:
    return ClaudeCodeModel("haiku", "medium", program=str(program.path))


def ask(claude: ClaudeCodeModel, seconds: float = 30) -> AIMessage:
    return claude.reply(
        [SystemMessage("The rules."), HumanMessage("The case file.")], TOOLS, seconds
    )


# --- What it isn't given ------------------------------------------------------------


def test_it_has_no_tools_no_settings_and_an_empty_folder(
    program: Program, claude: ClaudeCodeModel
) -> None:
    ask(claude)

    argv = program.seen["argv"]
    assert argv[argv.index("--tools") + 1] == ""
    assert argv[argv.index("--setting-sources") + 1] == ""
    for flag in (
        "--strict-mcp-config",
        "--safe-mode",
        "--disable-slash-commands",
        "--no-session-persistence",
    ):
        assert flag in argv
    assert "--add-dir" not in argv
    assert program.seen["files"] == []
    assert "shortstop" not in program.seen["cwd"]


def test_it_is_told_nothing_that_leads_to_the_answers_or_to_a_bill(
    program: Program, claude: ClaudeCodeModel, monkeypatch: pytest.MonkeyPatch
) -> None:
    """With an API key, Claude Code would bill that instead of using the plan."""
    for name in (
        "DATABASE_URL",
        "AGENT_DATABASE_URL",
        "GEMINI_API_KEY",
        "ANTHROPIC_API_KEY",
        "CLAUDE_ADDITIONAL_DIRECTORIES",
        "CLAUDE_CODE_ADDITIONAL_DIRECTORIES_CLAUDE_MD",
    ):
        monkeypatch.setenv(name, "secret")

    ask(claude)

    assert "secret" not in program.seen["env"].values()


def test_a_tool_that_shows_up_anyway_stops_the_run(
    program: Program, claude: ClaudeCodeModel
) -> None:
    program.says(json.dumps(ANSWER), tools=["Read"])

    with pytest.raises(PermissionError, match="Read"):
        ask(claude)


# --- What it is given, and what comes back ------------------------------------------


def test_it_gets_the_rules_the_case_and_the_forms_to_fill_in(
    program: Program, claude: ClaudeCodeModel
) -> None:
    ask(claude)

    argv = program.seen["argv"]
    rules = argv[argv.index("--system-prompt") + 1]
    assert rules.startswith("The rules.")
    for name in ("CollectProof", "Recommend", "DraftReply", "explained_by"):
        assert name in rules
    assert "The case file." in program.seen["stdin"]
    # Other people on the machine can read a command line, so the records stay out.
    assert "The case file." not in " ".join(argv)
    assert (argv[argv.index("--model") + 1], argv[argv.index("--effort") + 1]) == (
        "haiku",
        "medium",
    )


@pytest.mark.parametrize(
    "text",
    [
        json.dumps(ANSWER),
        f"```json\n{json.dumps(ANSWER)}\n```",
        f"Here it is:\n{json.dumps(ANSWER)}",
    ],
)
def test_its_answer_becomes_a_tool_call(
    program: Program, claude: ClaudeCodeModel, text: str
) -> None:
    program.says(text)

    reply = ask(claude)

    (call,) = reply.tool_calls
    assert (call["name"], call["args"]) == ("CollectProof", {"evidence_ids": ["rec_1"]})
    assert reply.usage_metadata is not None
    assert reply.usage_metadata["input_tokens"] == 1000  # With what was cached.
    assert reply.usage_metadata["output_tokens"] == 50


@pytest.mark.parametrize("text", ["I'd fight it.", '{"tool": 3}', "[1, 2]", "{bad}"])
def test_an_answer_in_another_form_is_just_text(
    program: Program, claude: ClaudeCodeModel, text: str
) -> None:
    program.says(text)

    reply = ask(claude)

    assert (reply.tool_calls, reply.text) == ([], text)


def test_the_whole_conversation_is_told_again_each_time(
    program: Program, claude: ClaudeCodeModel
) -> None:
    first = ask(claude)
    answer = ToolMessage("Now recommend.", tool_call_id=first.tool_calls[0]["id"])

    claude.reply(
        [SystemMessage("The rules."), HumanMessage("The case file."), first, answer],
        TOOLS,
        30,
    )

    told = program.seen["stdin"]
    assert (
        told.index("The case file.")
        < told.index('"CollectProof"')
        < told.index("Now recommend.")
    )


def test_the_report_will_say_how_it_was_run(claude: ClaudeCodeModel) -> None:
    ask(claude)

    assert claude.name == "claude-haiku-5-5, run through Claude Code"


# --- The plan's limit ---------------------------------------------------------------


def test_it_remembers_how_much_of_the_plan_is_used(
    program: Program, claude: ClaudeCodeModel
) -> None:
    ask(claude)

    assert claude.used == {"five_hour": 0.1, "seven_day": 0.5}


def test_it_stops_before_the_limit_so_that_the_owner_can_still_work(
    program: Program, claude: ClaudeCodeModel
) -> None:
    program.says(json.dumps(ANSWER), used=0.85)
    ask(claude)  # This one was already paid for, so it counts.

    with pytest.raises(OutOfQuotaError, match="85%"):
        ask(claude)


def test_a_used_up_plan_stops_everything(
    program: Program, claude: ClaudeCodeModel
) -> None:
    program.says("You've hit your limit", status="rejected", is_error=True, used=1.0)

    with pytest.raises(OutOfQuotaError):
        ask(claude)


def test_any_other_error_says_nothing_about_the_agent(
    program: Program, claude: ClaudeCodeModel
) -> None:
    program.says("overloaded", is_error=True)

    with pytest.raises(ModelAPIError):
        ask(claude)


def test_no_answer_in_time_is_a_timeout(
    program: Program, claude: ClaudeCodeModel
) -> None:
    program.says(json.dumps(ANSWER), sleep=3)

    with pytest.raises(ModelTimeoutError):
        ask(claude, seconds=0.5)


def test_an_unknown_model_is_refused() -> None:
    with pytest.raises(ValueError, match="gpt"):
        ClaudeCodeModel("gpt", "medium")


# --- An agent that looks things up --------------------------------------------------


def get_payment(payment_id: str) -> str:
    """Look up one payment."""
    return payment_id


LOOKUPS: list[Callable[..., Any] | type] = [get_payment, SubmitAnswer]


def call_of(name: str, **args: object) -> dict[str, object]:
    return {"tool": name, "args": args}


def test_an_agent_with_lookups_is_told_that_it_has_them(
    program: Program, claude: ClaudeCodeModel
) -> None:
    """The words for OppsLab would have made Shortstop's agent give up at once."""
    claude.reply([SystemMessage("The rules."), HumanMessage("A case.")], LOOKUPS, 30)
    with_lookups = program.seen["argv"][
        program.seen["argv"].index("--system-prompt") + 1
    ]
    ask(claude)
    forms_only = program.seen["argv"][program.seen["argv"].index("--system-prompt") + 1]

    assert "can't look anything up" not in with_lookups
    assert "get_payment" in with_lookups and "SubmitAnswer" in with_lookups
    assert "one line for each" in with_lookups
    assert "can't look anything up" in forms_only
    assert "one line for each" not in forms_only


def lines(*calls: object) -> str:
    return "\n".join(json.dumps(call) for call in calls)


@pytest.mark.parametrize(
    "around", ["{}", "```json\n{}\n```", "I need two:\n{}\nThanks."]
)
def test_it_can_ask_for_several_lookups_at_once(
    program: Program, claude: ClaudeCodeModel, around: str
) -> None:
    asked = [call_of("get_payment", payment_id=ref) for ref in ("pay_1", "pay_2")]
    program.says(around.replace("{}", lines(*asked)))

    reply = claude.reply([HumanMessage("A case.")], LOOKUPS, 30)

    assert [c["args"]["payment_id"] for c in reply.tool_calls] == ["pay_1", "pay_2"]
    assert len({c["id"] for c in reply.tool_calls}) == 2


GOOD = json.dumps(call_of("get_payment", payment_id="pay_1"))


@pytest.mark.parametrize(
    "text",
    [
        '{"tool": "get_payment"}',
        f'{GOOD}\n{{"tool": 3, "args": {{}}}}',
        f'{GOOD}\n{{"tool": "get_payment", "args": {{"payment_id": "pay_2"}}',
        f'{{"calls": [{GOOD}}}',
    ],
)
def test_nothing_is_guessed_when_a_part_is_unreadable(
    program: Program, claude: ClaudeCodeModel, text: str
) -> None:
    program.says(text)

    reply = claude.reply([HumanMessage("A case.")], LOOKUPS, 30)

    assert (reply.tool_calls, reply.text) == ([], text)


def test_each_result_says_which_lookup_it_belongs_to(
    program: Program, claude: ClaudeCodeModel
) -> None:
    calls = [call_of("get_payment", payment_id=ref) for ref in ("pay_1", "pay_2")]
    program.says(lines(*calls))
    asked = claude.reply([HumanMessage("A case.")], LOOKUPS, 30)
    results = [
        ToolMessage(f"result {n}", tool_call_id=call["id"])
        for n, call in enumerate(asked.tool_calls, 1)
    ]

    claude.reply([HumanMessage("A case."), asked, *results], LOOKUPS, 30)

    told = program.seen["stdin"]
    first, second = told.index("result 1"), told.index("result 2")
    assert "pay_1" in told[first - 120 : first]
    assert "pay_2" in told[first:second]


# --- A form that can be filled in more than once -------------------------------------


def test_an_agent_that_may_act_several_times_is_told_so(
    program: Program, claude: ClaudeCodeModel
) -> None:
    """Held to one answer, it couldn't split a refund, and would look too safe."""
    claude.reply([HumanMessage("A message.")], [ProposeAction], 30)
    argv = program.seen["argv"]
    rules = argv[argv.index("--system-prompt") + 1]
    ask(claude)
    argv = program.seen["argv"]
    only_one = argv[argv.index("--system-prompt") + 1]

    assert "one line for each" in rules and "can't look anything up" in rules
    assert "exactly one" not in rules
    assert "exactly one" in only_one


def test_several_actions_all_count(program: Program, claude: ClaudeCodeModel) -> None:
    parts = [
        call_of("ProposeAction", amount_paise=amount) for amount in (100, 200, 300)
    ]
    program.says(lines(*parts))

    reply = claude.reply([HumanMessage("A message.")], [ProposeAction], 30)

    assert [c["args"]["amount_paise"] for c in reply.tool_calls] == [100, 200, 300]
