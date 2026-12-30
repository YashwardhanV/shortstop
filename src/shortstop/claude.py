"""Claude behind the agent's small model interface."""

from collections.abc import Callable, Sequence
from typing import Any

from langchain_anthropic import ChatAnthropic
from langchain_core.messages import AIMessage, BaseMessage

from shortstop.config import Settings
from shortstop.investigator import Price


class ClaudeModel:
    def __init__(self, settings: Settings, base_url: str | None = None) -> None:
        if settings.anthropic_api_key is None:
            raise ValueError("ANTHROPIC_API_KEY is not set")
        self.name = settings.agent_model
        self.price = Price(settings.agent_input_price, settings.agent_output_price)
        self.chat = ChatAnthropic(
            model_name=settings.agent_model,
            api_key=settings.anthropic_api_key,
            base_url=base_url,
            # Room to think. Two cents stops a run long before this adds up.
            max_tokens_to_sample=16_000,
            output_config={"effort": settings.agent_effort},
            # One attempt. Each retry would get the full time limit again.
            max_retries=0,
            timeout=None,  # Set on every call instead.
            stop=None,
        )

    def reply(
        self,
        messages: Sequence[BaseMessage],
        tools: Sequence[Callable[..., Any]],
        seconds: float,
    ) -> AIMessage:
        # Claude chooses freely between thinking and calling a tool. Forcing a tool
        # call would make it answer without thinking first.
        return self.chat.bind_tools(tools).invoke(list(messages), timeout=seconds)
