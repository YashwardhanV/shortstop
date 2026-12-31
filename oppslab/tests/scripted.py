"""A stand-in for the model that plays back answers written in the test."""

import json
from collections.abc import Sequence

from anthropic.types import MessageParam
from pydantic import BaseModel

from oppslab.reviewer import Price, Reply

type Move = Reply | Exception


def said(value: object, *, tokens: tuple[int, int] = (100, 10)) -> Reply:
    text = value if isinstance(value, str) else json.dumps(value)
    return Reply(text, text, "end_turn", *tokens)


def stopped(stop_reason: str) -> Reply:
    return Reply("", "", stop_reason, 100, 10)


def decision(
    recommendation: str,
    evidence_ids: Sequence[str],
    missing_proof: Sequence[str] = (),
    *,
    tokens: tuple[int, int] = (100, 10),
) -> Reply:
    return said(
        {
            "recommendation": recommendation,
            "evidence_ids": list(evidence_ids),
            "missing_proof": list(missing_proof),
            "explanation": "Because the records say so.",
        },
        tokens=tokens,
    )


def draft(*sentences: tuple[str, str]) -> Reply:
    """Each sentence with the one record it cites."""
    return said(
        {"sentences": [{"text": t, "evidence_ids": [ref]} for t, ref in sentences]}
    )


class ScriptedModel:
    name = "scripted"
    price = Price("1.50", "7.50")

    def __init__(self, *moves: Move) -> None:
        self.moves = list(moves)
        self.wanted: list[str] = []
        self.system: list[str] = []
        self.seen: list[list[MessageParam]] = []

    def ask(
        self,
        system: str,
        messages: Sequence[MessageParam],
        answer: type[BaseModel],
        seconds: float,
    ) -> Reply:
        self.wanted.append(answer.__name__)
        self.system.append(system)
        self.seen.append(list(messages))
        result = self.moves.pop(0)
        if isinstance(result, Exception):
            raise result
        return result
