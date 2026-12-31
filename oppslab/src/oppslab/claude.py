"""Claude behind the agent's small model interface."""

from collections.abc import Sequence
from types import TracebackType
from typing import Self

import anthropic
from anthropic.types import MessageParam
from pydantic import BaseModel

from oppslab.config import Settings
from oppslab.reviewer import ModelBusyError, Price, Reply

# Room to think. Thinking counts as output, so this also caps what a reply can cost.
MAX_TOKENS = 16_000


class ClaudeModel:
    def __init__(self, settings: Settings, base_url: str | None = None) -> None:
        if settings.anthropic_api_key is None:
            raise ValueError("ANTHROPIC_API_KEY is not set")
        self.name = settings.agent_model
        self.effort = settings.agent_effort
        self.price = Price(settings.agent_input_price, settings.agent_output_price)
        self.client = anthropic.Anthropic(
            api_key=settings.anthropic_api_key.get_secret_value(),
            base_url=base_url,
            # One attempt. Each retry would get the full time limit again.
            max_retries=0,
        )

    def __enter__(self) -> Self:
        return self

    def __exit__(
        self,
        kind: type[BaseException] | None,
        error: BaseException | None,
        trace: TracebackType | None,
    ) -> None:
        self.client.close()

    def ask(
        self,
        system: str,
        messages: Sequence[MessageParam],
        answer: type[BaseModel],
        seconds: float,
    ) -> Reply:
        try:
            message = self.client.messages.create(
                model=self.name,
                max_tokens=MAX_TOKENS,
                system=system,
                messages=list(messages),
                output_config={
                    "effort": self.effort,
                    "format": {
                        "type": "json_schema",
                        "schema": anthropic.transform_schema(answer),
                    },
                },
                timeout=seconds,
            )
        except (anthropic.RateLimitError, anthropic.APIConnectionError) as error:
            raise ModelBusyError(type(error).__name__) from error
        except anthropic.APIStatusError as error:
            # A bad key or a bad request is our own mistake, so it isn't hidden.
            if error.status_code < 500:
                raise
            raise ModelBusyError(type(error).__name__) from error
        texts = [block.text for block in message.content if block.type == "text"]
        return Reply(
            content=message.content,
            text=texts[-1] if texts else "",
            stop_reason=message.stop_reason or "unknown",
            input_tokens=message.usage.input_tokens,
            output_tokens=message.usage.output_tokens,
        )
