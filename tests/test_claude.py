"""What Claude is sent, checked with a local server in Anthropic's place."""

import json
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, HTTPServer
from threading import Thread
from typing import Any

import pytest
from langchain_core.exceptions import ModelAuthenticationError, ModelRateLimitError
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage
from pydantic import SecretStr

from shortstop.claude import ClaudeModel
from shortstop.config import Settings
from shortstop.investigator import TOOL_NAMES, SubmitAnswer, investigate
from shortstop.testdata.generator import Dataset
from shortstop.tools import Toolbox

THOUGHT = {"type": "thinking", "thinking": "", "signature": "signed-by-anthropic"}


class FakeAnthropic(HTTPServer):
    status = 200
    # Each reply's content blocks, in the order they will be sent.
    replies: list[list[dict[str, Any]]]
    requests: list[dict[str, Any]]


class Handler(BaseHTTPRequestHandler):
    server: FakeAnthropic

    def do_POST(self) -> None:
        body = json.loads(self.rfile.read(int(self.headers["content-length"])))
        self.server.requests.append({"path": self.path, "body": body})
        if self.server.status == 200:
            reply: dict[str, Any] = {
                "id": "msg_1",
                "type": "message",
                "role": "assistant",
                "model": body["model"],
                "content": self.server.replies.pop(0),
                "stop_reason": "tool_use",
                "stop_sequence": None,
                "usage": {"input_tokens": 50, "output_tokens": 37},
            }
        else:
            error = {"type": "some_error", "message": "no"}
            reply = {"type": "error", "error": error}
        data = json.dumps(reply).encode()
        self.send_response(self.server.status)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, format: str, *args: object) -> None:
        pass


def use(name: str, **args: object) -> dict[str, Any]:
    return {"type": "tool_use", "id": f"toolu_{name}", "name": name, "input": args}


@pytest.fixture
def anthropic(monkeypatch: pytest.MonkeyPatch) -> Iterator[FakeAnthropic]:
    monkeypatch.setenv("NO_PROXY", "127.0.0.1")
    server = FakeAnthropic(("127.0.0.1", 0), Handler)
    server.replies = []
    server.requests = []
    thread = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01})
    thread.start()
    yield server
    server.shutdown()
    thread.join()
    server.server_close()


@pytest.fixture
def claude(anthropic: FakeAnthropic) -> ClaudeModel:
    return ClaudeModel(
        Settings(anthropic_api_key=SecretStr("k")),
        base_url=f"http://127.0.0.1:{anthropic.server_port}",
    )


def ask(claude: ClaudeModel) -> AIMessage:
    lookups = [getattr(Toolbox, name) for name in TOOL_NAMES]
    return claude.reply(
        [SystemMessage("rules"), HumanMessage("the case")],
        [*lookups, SubmitAnswer],
        seconds=30,
    )


def test_sends_haiku_every_tool_and_lets_it_think(
    anthropic: FakeAnthropic, claude: ClaudeModel
) -> None:
    anthropic.replies = [[use("list_refunds", payment_id="pay_1")]]

    ask(claude)

    body = anthropic.requests[0]["body"]
    declared = {tool["name"]: tool for tool in body["tools"]}
    assert body["model"] == "claude-haiku-5-5"
    assert body["output_config"] == {"effort": "medium"}
    assert set(declared) == {*TOOL_NAMES, "SubmitAnswer"}
    assert all(tool["description"] for tool in declared.values())
    assert "WRONG_REFERENCE" in json.dumps(declared["SubmitAnswer"])
    # Haiku 5.5 refuses sampling settings, and a forced tool call skips thinking.
    assert not {"temperature", "top_p", "top_k", "tool_choice"} & body.keys()


def test_reads_the_tool_call_and_the_token_count(
    anthropic: FakeAnthropic, claude: ClaudeModel
) -> None:
    anthropic.replies = [[THOUGHT, use("list_refunds", payment_id="pay_1")]]

    reply = ask(claude)

    (call,) = reply.tool_calls
    assert (call["name"], call["args"]) == ("list_refunds", {"payment_id": "pay_1"})
    assert reply.usage_metadata is not None
    assert reply.usage_metadata["input_tokens"] == 50
    assert reply.usage_metadata["output_tokens"] == 37


def test_a_whole_run_only_ever_adds_to_the_conversation(
    anthropic: FakeAnthropic, claude: ClaudeModel, tools: Toolbox, test_cases: Dataset
) -> None:
    """Claude can refuse its own earlier thinking if anything before it was edited."""
    case = next(case for case in test_cases.cases if case.transaction_id)
    anthropic.replies = [
        [THOUGHT, use("get_payment", payment_or_order_id=case.transaction_id)],
        [THOUGHT, use("find_ledger_entries", reference=case.transaction_id)],
        [
            use(
                "SubmitAnswer",
                findings=[],
                confidence="low",
                explanation="The records don't settle it.",
            )
        ],
    ]

    result = investigate(case.id, claude, tools)

    assert result.stop_reason == "answered"
    assert result.cost_microusd == 71  # 150 tokens in and 111 out, rounded up.
    first, second, third = (request["body"] for request in anthropic.requests)
    for earlier, later in ((first, second), (second, third)):
        assert later["system"] == earlier["system"]
        assert later["tools"] == earlier["tools"]
        assert later["messages"][: len(earlier["messages"])] == earlier["messages"]
    assert THOUGHT in third["messages"][1]["content"]


@pytest.mark.parametrize(
    ("status", "error"), [(429, ModelRateLimitError), (401, ModelAuthenticationError)]
)
def test_an_error_is_reported_after_one_attempt(
    anthropic: FakeAnthropic, claude: ClaudeModel, status: int, error: type[Exception]
) -> None:
    anthropic.status = status

    with pytest.raises(error):
        ask(claude)

    assert len(anthropic.requests) == 1


def test_an_empty_key_counts_as_missing(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "")

    assert Settings().anthropic_api_key is None


def test_a_missing_key_is_an_error() -> None:
    with pytest.raises(ValueError, match="ANTHROPIC_API_KEY"):
        ClaudeModel(Settings(anthropic_api_key=None))
