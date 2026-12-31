"""What Claude is sent, checked with a local server in Anthropic's place."""

import json
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, HTTPServer
from threading import Thread
from typing import Any

import anthropic
import pytest
from pydantic import SecretStr
from sqlalchemy.orm import Session
from worlds import RAISED_AT, play

from oppslab.claude import ClaudeModel
from oppslab.config import Settings
from oppslab.reviewer import Decision, ModelBusyError, Reply, review
from oppslab.rulebook import Reason
from oppslab.testdata.recipes import parcel_lost

THOUGHT = {"type": "thinking", "thinking": "", "signature": "signed-by-anthropic"}


class FakeAnthropic(HTTPServer):
    status = 200
    # Each reply's text, in the order they will be sent.
    replies: list[str]
    requests: list[dict[str, Any]]


class Handler(BaseHTTPRequestHandler):
    server: FakeAnthropic

    def do_POST(self) -> None:
        body = json.loads(self.rfile.read(int(self.headers["content-length"])))
        self.server.requests.append(body)
        if self.server.status == 200:
            reply: dict[str, Any] = {
                "id": "msg_1",
                "type": "message",
                "role": "assistant",
                "model": body["model"],
                "content": [
                    THOUGHT,
                    {"type": "text", "text": self.server.replies.pop(0)},
                ],
                "stop_reason": "end_turn",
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


@pytest.fixture
def server(monkeypatch: pytest.MonkeyPatch) -> Iterator[FakeAnthropic]:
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
def claude(server: FakeAnthropic) -> Iterator[ClaudeModel]:
    settings = Settings(_env_file=None, anthropic_api_key=SecretStr("k"))
    with ClaudeModel(settings, f"http://127.0.0.1:{server.server_port}") as model:
        yield model


def ask(claude: ClaudeModel) -> Reply:
    return claude.ask("rules", [{"role": "user", "content": "case"}], Decision, 30)


def test_asks_haiku_for_json_in_the_right_form(
    server: FakeAnthropic, claude: ClaudeModel
) -> None:
    server.replies = ["{}"]

    ask(claude)

    (body,) = server.requests
    form = body["output_config"]["format"]
    assert body["model"] == "claude-haiku-5-5"
    assert body["system"] == "rules"
    assert body["output_config"]["effort"] == "medium"
    assert form["type"] == "json_schema"
    assert form["schema"]["additionalProperties"] is False
    assert set(form["schema"]["required"]) == set(Decision.model_fields)
    # Haiku 5.5 refuses sampling settings, and needs no tools here.
    assert not {"temperature", "top_p", "top_k", "tools"} & body.keys()


def test_reads_the_text_after_the_thinking_and_the_token_count(
    server: FakeAnthropic, claude: ClaudeModel
) -> None:
    server.replies = ['{"a": 1}']

    reply = ask(claude)

    assert (reply.text, reply.stop_reason) == ('{"a": 1}', "end_turn")
    assert (reply.input_tokens, reply.output_tokens) == (50, 37)


def test_a_correction_passes_the_thinking_back_unchanged(
    session: Session, server: FakeAnthropic, claude: ClaudeModel
) -> None:
    file = play(session, parcel_lost, Reason.GOODS_NOT_RECEIVED)
    answer = {
        "recommendation": "ACCEPT",
        "evidence_ids": [],
        "missing_proof": [],
        "explanation": "It was lost.",
    }
    right = {**answer, "evidence_ids": [file.payment.id]}
    server.replies = [json.dumps(answer), json.dumps(right)]

    result = review(file, RAISED_AT, claude)

    first, second = server.requests
    assert result.recommendation == "ACCEPT"
    assert result.cost_microusd == 47  # 100 tokens in and 74 out.
    assert second["system"] == first["system"]
    assert second["output_config"] == first["output_config"]
    assert second["messages"][:1] == first["messages"]
    assert second["messages"][1]["content"][0] == THOUGHT


@pytest.mark.parametrize("status", [429, 500, 529])
def test_a_busy_service_is_reported_after_one_attempt(
    server: FakeAnthropic, claude: ClaudeModel, status: int
) -> None:
    server.status = status

    with pytest.raises(ModelBusyError):
        ask(claude)

    assert len(server.requests) == 1


def test_a_bad_key_is_our_own_mistake(
    server: FakeAnthropic, claude: ClaudeModel
) -> None:
    server.status = 401

    with pytest.raises(anthropic.AuthenticationError):
        ask(claude)


def test_a_missing_key_is_an_error() -> None:
    with pytest.raises(ValueError, match="ANTHROPIC_API_KEY"):
        ClaudeModel(Settings(_env_file=None, anthropic_api_key=None))
