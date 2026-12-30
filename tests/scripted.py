"""A stand-in for the model that plays back moves written in the test."""

from collections.abc import Sequence
from typing import Any

from langchain_core.messages import AIMessage, BaseMessage

from shortstop.investigator import Price

type Move = AIMessage | Exception


def call(name: str, /, **args: object) -> dict[str, Any]:
    return {"name": name, "args": args, "id": f"call_{name}", "type": "tool_call"}


def move(*calls: dict[str, Any], tokens: tuple[int, int] = (100, 10)) -> AIMessage:
    return AIMessage(
        content="",
        tool_calls=list(calls),
        usage_metadata={
            "input_tokens": tokens[0],
            "output_tokens": tokens[1],
            "total_tokens": sum(tokens),
        },
    )


def answer(*findings: tuple[str, list[str]], confidence: str = "high") -> AIMessage:
    return move(
        call(
            "SubmitAnswer",
            findings=[{"cause": c, "evidence_ids": ids} for c, ids in findings],
            confidence=confidence,
            explanation="Because the records say so.",
        )
    )


class ScriptedModel:
    name = "scripted"
    price = Price(input_usd_per_million="1.50", output_usd_per_million="7.50")

    def __init__(self, *moves: Move) -> None:
        self.moves = list(moves)
        self.offered: list[tuple[str, ...]] = []
        self.seen: list[list[BaseMessage]] = []

    def reply(
        self, messages: Sequence[BaseMessage], tools: Sequence[Any], seconds: float
    ) -> AIMessage:
        self.offered.append(tuple(tool.__name__ for tool in tools))
        self.seen.append(list(messages))
        result = self.moves.pop(0)
        if isinstance(result, Exception):
            raise result
        return result
