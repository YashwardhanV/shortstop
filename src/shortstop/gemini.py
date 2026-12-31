"""Gemini behind the agent's small model interface, kept within a free key's limits.

Google limits a free key by requests a minute and requests a day. Requests are spread
over the minute here, and the time spent waiting doesn't count as the agent's. When the
day's requests are used up, everything stops at once, so that nothing is scored as a
failure that never reached the model.
"""

import re
import time
from collections.abc import Callable, Sequence
from threading import Lock
from typing import Any

from langchain_core.exceptions import ModelAPIError, ModelRateLimitError
from langchain_core.messages import AIMessage, BaseMessage
from langchain_google_genai import ChatGoogleGenerativeAI

from shortstop.config import Settings
from shortstop.investigator import OutOfQuotaError, Price

TRIES = 3
# When Google doesn't say how long to wait.
A_MINUTE = 60.0
# When Google itself had an error. It is usually over after a moment.
A_MOMENT = 5.0

# Google's words for a reply that isn't finished, in the words the agent knows.
CUT_OFF = {
    "MAX_TOKENS": "max_tokens",
    "SAFETY": "refusal",
    "RECITATION": "refusal",
    "BLOCKLIST": "refusal",
    "PROHIBITED_CONTENT": "refusal",
    "SPII": "refusal",
}


class GeminiModel:
    def __init__(
        self,
        settings: Settings,
        base_url: str | None = None,
        now: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        if settings.gemini_api_key is None:
            raise ValueError("GEMINI_API_KEY is not set")
        self.name = settings.agent_model
        self.price = Price(settings.agent_input_price, settings.agent_output_price)
        self.gap = 60 / settings.agent_calls_per_minute
        self.now, self.sleep = now, sleep
        self.lock = Lock()
        self.next_turn = now()
        self.waited = 0.0
        self.chat = ChatGoogleGenerativeAI(
            model=settings.agent_model,
            google_api_key=settings.gemini_api_key,
            base_url=base_url,
            thinking_level=settings.agent_effort,
            # Room to think. Two cents stops a run long before this adds up.
            max_output_tokens=16_000,
            # One attempt. Each retry would get the full time limit again.
            max_retries=1,
        )

    def clock(self) -> float:
        """The time, without the time spent waiting for a turn.

        This is exact with one worker. With more, their waits are all taken off.
        """
        return self.now() - self.waited

    def reply(
        self,
        messages: Sequence[BaseMessage],
        tools: Sequence[Callable[..., Any]],
        seconds: float,
    ) -> AIMessage:
        # Gemini chooses freely between thinking and calling a tool.
        chat = self.chat.bind_tools(tools)
        for attempt in range(1, TRIES + 1):
            self.wait_for_a_turn()
            try:
                reply = chat.invoke(list(messages), timeout=seconds)
            except ModelRateLimitError as error:
                said = str(error)
                if "PerDay" in said:
                    raise OutOfQuotaError(out_of_quota(said)) from None
                if attempt == TRIES:
                    raise
                self.hold_off(asked_to_wait(said))
                continue
            except ModelAPIError:
                if attempt == TRIES:
                    raise
                self.hold_off(A_MOMENT * attempt)
                continue
            ended = CUT_OFF.get(str(reply.response_metadata.get("finish_reason")))
            if ended is not None:
                reply.response_metadata["stop_reason"] = ended
            return reply
        raise AssertionError("the last try returns or raises")

    # --- Keeping to the limits --------------------------------------------------------

    def wait_for_a_turn(self) -> None:
        with self.lock:
            now = self.now()
            turn = max(now, self.next_turn)
            self.next_turn = turn + self.gap
        if turn > now:
            self.sleep(turn - now)
            with self.lock:
                self.waited += turn - now

    def hold_off(self, seconds: float) -> None:
        with self.lock:
            self.next_turn = max(self.next_turn, self.now() + seconds)


def asked_to_wait(said: str) -> float:
    found = re.search(r"retryDelay\W+(\d+(?:\.\d+)?)s", said)
    return float(found[1]) if found else A_MINUTE


def out_of_quota(said: str) -> str:
    found = re.search(r"quotaValue\W+(\d+)", said)
    limit = f" ({found[1]})" if found else ""
    return f"The free Gemini requests for today are used up{limit}."
