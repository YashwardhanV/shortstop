"""What Gemini is sent, checked with a local server in Google's place."""

import base64
import json
from collections.abc import Iterator
from http.server import BaseHTTPRequestHandler, HTTPServer
from threading import Thread
from typing import Any

import pytest
from langchain_core.exceptions import ModelAPIError, ModelRateLimitError
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage
from pydantic import SecretStr

from shortstop.config import Settings
from shortstop.gemini import GeminiModel
from shortstop.investigator import (
    TOOL_NAMES,
    OutOfQuotaError,
    SubmitAnswer,
    investigate,
)
from shortstop.testdata.generator import Dataset
from shortstop.tools import Toolbox

SIGNATURE = base64.b64encode(b"signed-by-google").decode()


def quota_error(quota_id: str, value: str = "15", wait: str = "7s") -> dict[str, Any]:
    """The way Google words a 429."""
    kind = "type.googleapis.com/google.rpc"
    return {
        "error": {
            "code": 429,
            "message": "You exceeded your current quota.",
            "status": "RESOURCE_EXHAUSTED",
            "details": [
                {
                    "@type": f"{kind}.QuotaFailure",
                    "violations": [{"quotaId": quota_id, "quotaValue": value}],
                },
                {"@type": f"{kind}.RetryInfo", "retryDelay": wait},
            ],
        }
    }


A_MINUTE = quota_error("GenerateRequestsPerMinutePerProjectPerModel-FreeTier")
A_DAY = quota_error("GenerateRequestsPerDayPerProjectPerModel-FreeTier", "500", "39s")


class FakeGoogle(HTTPServer):
    # What to answer, in order: the parts of a reply, or a status with an error.
    replies: list[list[dict[str, Any]] | tuple[int, dict[str, Any]]]
    finish: str = "STOP"
    requests: list[dict[str, Any]]


class Handler(BaseHTTPRequestHandler):
    server: FakeGoogle

    def do_POST(self) -> None:
        body = json.loads(self.rfile.read(int(self.headers["content-length"])))
        key = self.headers["x-goog-api-key"]
        self.server.requests.append({"path": self.path, "body": body, "key": key})
        reply = self.server.replies.pop(0)
        if isinstance(reply, tuple):
            status, answer = reply
        else:
            status = 200
            answer = {
                "candidates": [
                    {
                        "content": {"role": "model", "parts": reply},
                        "finishReason": self.server.finish,
                    }
                ],
                "usageMetadata": {
                    "promptTokenCount": 50,
                    "candidatesTokenCount": 7,
                    "thoughtsTokenCount": 30,
                    "totalTokenCount": 87,
                },
            }
        data = json.dumps(answer).encode()
        self.send_response(status)
        self.send_header("content-type", "application/json")
        self.send_header("content-length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, format: str, *args: object) -> None:
        pass


def use(name: str, **args: object) -> dict[str, Any]:
    return {
        "functionCall": {"name": name, "args": args},
        "thoughtSignature": SIGNATURE,
    }


LOOKUP = use("list_refunds", payment_id="pay_1")


@pytest.fixture
def google(monkeypatch: pytest.MonkeyPatch) -> Iterator[FakeGoogle]:
    monkeypatch.setenv("NO_PROXY", "127.0.0.1")
    server = FakeGoogle(("127.0.0.1", 0), Handler)
    server.replies = []
    server.requests = []
    thread = Thread(target=server.serve_forever, kwargs={"poll_interval": 0.01})
    thread.start()
    yield server
    server.shutdown()
    thread.join()
    server.server_close()


class Time:
    """A clock that only moves when somebody waits."""

    def __init__(self) -> None:
        self.seconds = 1_000.0
        self.waits: list[float] = []

    def now(self) -> float:
        return self.seconds

    def sleep(self, seconds: float) -> None:
        self.waits.append(seconds)
        self.seconds += seconds


@pytest.fixture
def time() -> Time:
    return Time()


@pytest.fixture
def gemini(google: FakeGoogle, time: Time) -> GeminiModel:
    return GeminiModel(
        Settings(gemini_api_key=SecretStr("k"), agent_calls_per_minute=12),
        base_url=f"http://127.0.0.1:{google.server_port}",
        now=time.now,
        sleep=time.sleep,
    )


def ask(gemini: GeminiModel) -> AIMessage:
    lookups = [getattr(Toolbox, name) for name in TOOL_NAMES]
    return gemini.reply(
        [SystemMessage("rules"), HumanMessage("the case")],
        [*lookups, SubmitAnswer],
        seconds=30,
    )


# --- What is sent, and what comes back ----------------------------------------------


def test_sends_every_tool_and_lets_it_think(
    google: FakeGoogle, gemini: GeminiModel
) -> None:
    google.replies = [[LOOKUP]]

    ask(gemini)

    (request,) = google.requests
    body = request["body"]
    declared = {
        tool["name"]: tool
        for group in body["tools"]
        for tool in group["functionDeclarations"]
    }
    config = body["generationConfig"]
    assert "gemini-3.5-flash-lite:generateContent" in request["path"]
    assert request["key"] == "k"
    assert list(config["thinkingConfig"].values()) == ["MEDIUM"]
    assert set(declared) == {*TOOL_NAMES, "SubmitAnswer"}
    assert all(tool["description"] for tool in declared.values())
    assert "WRONG_REFERENCE" in json.dumps(declared["SubmitAnswer"])
    # This model refuses sampling settings.
    assert not {"temperature", "topP", "topK"} & config.keys()


def test_reads_the_tool_call_and_counts_thinking_as_output(
    google: FakeGoogle, gemini: GeminiModel
) -> None:
    google.replies = [[LOOKUP]]

    reply = ask(gemini)

    (call,) = reply.tool_calls
    assert (call["name"], call["args"]) == ("list_refunds", {"payment_id": "pay_1"})
    assert reply.usage_metadata is not None
    assert reply.usage_metadata["input_tokens"] == 50
    assert reply.usage_metadata["output_tokens"] == 37


def test_a_whole_run_only_ever_adds_to_the_conversation(
    google: FakeGoogle, gemini: GeminiModel, tools: Toolbox, test_cases: Dataset
) -> None:
    """Gemini needs its own signed thoughts back exactly as it sent them."""
    case = next(case for case in test_cases.cases if case.transaction_id)
    google.replies = [
        [use("get_payment", payment_or_order_id=case.transaction_id)],
        [use("find_ledger_entries", reference=case.transaction_id)],
        [
            use(
                "SubmitAnswer",
                findings=[],
                confidence="low",
                explanation="The records don't settle it.",
            )
        ],
    ]

    result = investigate(case.id, gemini, tools)

    assert result.stop_reason == "answered"
    # Only waiting took any time here, and that isn't the agent's.
    assert result.duration_ms == 0
    # 150 tokens in at $0.30 a million and 111 out at $2.50, rounded up.
    assert result.cost_microusd == 323
    first, second, third = (request["body"] for request in google.requests)
    for earlier, later in ((first, second), (second, third)):
        assert later["systemInstruction"] == earlier["systemInstruction"]
        assert later["tools"] == earlier["tools"]
        assert later["contents"][: len(earlier["contents"])] == earlier["contents"]
    (sent_back,) = third["contents"][1]["parts"]
    assert sent_back["functionCall"]["name"] == "get_payment"
    assert sent_back["thoughtSignature"] == SIGNATURE


@pytest.mark.parametrize(
    ("finish", "stop_reason"),
    [("MAX_TOKENS", "max_tokens"), ("SAFETY", "refusal"), ("STOP", None)],
)
def test_a_reply_that_was_cut_off_says_so(
    google: FakeGoogle, gemini: GeminiModel, finish: str, stop_reason: str | None
) -> None:
    google.finish = finish
    google.replies = [[{"text": "I think"}]]

    assert ask(gemini).response_metadata.get("stop_reason") == stop_reason


# --- Keeping to the free limits -----------------------------------------------------


def test_requests_are_spread_over_the_minute(
    google: FakeGoogle, gemini: GeminiModel, time: Time
) -> None:
    google.replies = [[LOOKUP]] * 3

    for _ in range(3):
        ask(gemini)

    assert time.waits == [5, 5]  # Twelve a minute.


def test_a_request_after_a_pause_does_not_wait(
    google: FakeGoogle, gemini: GeminiModel, time: Time
) -> None:
    google.replies = [[LOOKUP]] * 2

    ask(gemini)
    time.seconds += 60
    ask(gemini)

    assert time.waits == []


def test_waiting_for_a_turn_is_not_the_agents_time(
    google: FakeGoogle, gemini: GeminiModel, time: Time
) -> None:
    google.replies = [[LOOKUP]] * 2
    before = gemini.clock()

    ask(gemini)
    time.seconds += 2  # The model thinks for two seconds.
    ask(gemini)

    assert gemini.clock() - before == 2


def test_the_limit_for_a_minute_is_waited_out(
    google: FakeGoogle, gemini: GeminiModel, time: Time
) -> None:
    google.replies = [(429, A_MINUTE), [LOOKUP]]
    before = gemini.clock()

    reply = ask(gemini)

    assert reply.tool_calls
    assert sum(time.waits) >= 7  # As long as Google asked for.
    assert gemini.clock() == before


def test_the_limit_for_a_day_stops_everything_at_once(
    google: FakeGoogle, gemini: GeminiModel, time: Time
) -> None:
    google.replies = [(429, A_DAY)]

    with pytest.raises(OutOfQuotaError, match="500"):
        ask(gemini)

    assert len(google.requests) == 1
    assert time.waits == []


def test_a_limit_that_never_ends_is_an_error(
    google: FakeGoogle, gemini: GeminiModel
) -> None:
    google.replies = [(429, A_MINUTE)] * 9

    with pytest.raises(ModelRateLimitError):
        ask(gemini)

    assert len(google.requests) == 3


def broken(status: int) -> tuple[int, dict[str, Any]]:
    error = {"code": status, "message": "no", "status": "UNAVAILABLE"}
    return status, {"error": error}


@pytest.mark.parametrize("status", [500, 503])
def test_an_error_at_google_is_tried_again_after_a_moment(
    google: FakeGoogle, gemini: GeminiModel, time: Time, status: int
) -> None:
    google.replies = [broken(status), [LOOKUP]]
    before = gemini.clock()

    reply = ask(gemini)

    assert reply.tool_calls
    assert len(google.requests) == 2
    assert sum(time.waits) >= 5
    assert gemini.clock() == before


def test_a_broken_service_is_reported_after_three_attempts(
    google: FakeGoogle, gemini: GeminiModel
) -> None:
    google.replies = [broken(503)] * 9

    with pytest.raises(ModelAPIError):
        ask(gemini)

    assert len(google.requests) == 3


def test_a_refused_key_is_an_error_and_is_never_shown(google: FakeGoogle) -> None:
    error = {"error": {"code": 403, "message": "no", "status": "PERMISSION_DENIED"}}
    google.replies = [(403, error)]
    gemini = GeminiModel(
        Settings(gemini_api_key=SecretStr("very-secret-key")),
        base_url=f"http://127.0.0.1:{google.server_port}",
    )

    with pytest.raises(Exception, match="403") as refused:
        ask(gemini)

    assert "very-secret-key" not in repr(refused.value)


# --- The key ------------------------------------------------------------------------


def test_an_empty_key_counts_as_missing(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GEMINI_API_KEY", "")

    assert Settings().gemini_api_key is None


def test_a_missing_key_is_an_error() -> None:
    with pytest.raises(ValueError, match="GEMINI_API_KEY"):
        GeminiModel(Settings(gemini_api_key=None))
