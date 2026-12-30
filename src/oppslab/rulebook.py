"""Which proof a dispute needs. The answer depends on the day it was raised."""

import tomllib
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from enum import StrEnum
from pathlib import Path
from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

RULEBOOK_FILE = Path(__file__).with_name("rulebook.toml")
IST = timezone(timedelta(hours=5, minutes=30))

type Method = Literal["card", "upi"]


class Reason(StrEnum):
    """What the customer says went wrong."""

    GOODS_NOT_RECEIVED = "GOODS_NOT_RECEIVED"
    REFUND_NOT_PROCESSED = "REFUND_NOT_PROCESSED"
    CHARGED_TWICE = "CHARGED_TWICE"
    NOT_RECOGNISED = "NOT_RECOGNISED"


class Proof(StrEnum):
    """A kind of record that can prove something."""

    DELIVERY = "delivery"
    CHAT = "chat"
    POLICY = "policy"
    REFUND = "refund"
    BANK_ENTRY = "bank"
    AUTHORISATION = "authorisation"
    INVOICE = "invoice"
    PAYMENT_RECEIPT = "payment_receipt"


class Rule(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    reason: Reason
    method: Method
    since: date
    # The first day that this rule no longer applies.
    until: date | None = None
    needed: list[Proof] = Field(min_length=1)
    helpful: list[Proof]
    source: str
    # Has somebody read the original source, and not only a summary?
    confirmed: bool

    def applies_on(self, day: date) -> bool:
        return self.since <= day and (self.until is None or day < self.until)


class Rulebook(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    version: str = Field(min_length=1)
    rules: list[Rule]

    @model_validator(mode="after")
    def one_rule_for_every_day(self) -> Self:
        groups: dict[tuple[Reason, str], list[Rule]] = defaultdict(list)
        for rule in self.rules:
            groups[rule.reason, rule.method].append(rule)
        for name, rules in groups.items():
            rules.sort(key=lambda rule: rule.since)
            for earlier, later in zip(rules, rules[1:], strict=False):
                if earlier.until is None or earlier.until > later.since:
                    raise ValueError(f"two rules for {name} overlap")
                if earlier.until < later.since:
                    raise ValueError(f"there is a gap between two rules for {name}")
            if rules[-1].until is not None:
                raise ValueError(f"the last rule for {name} must not have an end")
        return self

    def rule_for(self, reason: Reason, method: Method, day: date) -> Rule:
        for rule in self.rules:
            if (rule.reason, rule.method) == (reason, method) and rule.applies_on(day):
                return rule
        raise LookupError(f"there is no rule for {reason} by {method} on {day}")


def load_rulebook() -> Rulebook:
    return Rulebook.model_validate(tomllib.loads(RULEBOOK_FILE.read_text()))


def day_in_india(moment: datetime) -> date:
    return moment.astimezone(IST).date()
