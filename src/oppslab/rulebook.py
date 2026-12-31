"""Finds the rule for a dispute: what its code means and which proof answers it.

The rules themselves are in rulebook.toml. Codes change, so a rule only holds between
two days, and a dispute gets the rule that was in force on the day it was raised.
"""

import tomllib
from datetime import date, datetime, timedelta, timezone
from enum import StrEnum
from functools import cache
from itertools import combinations
from pathlib import Path
from typing import Protocol, Self

from pydantic import BaseModel, ConfigDict, Field, model_validator

RULEBOOK_FILE = Path(__file__).with_name("rulebook.toml")
IST = timezone(timedelta(hours=5, minutes=30))


class Reason(StrEnum):
    """What the customer says went wrong."""

    GOODS_NOT_RECEIVED = "GOODS_NOT_RECEIVED"
    REFUND_NOT_PROCESSED = "REFUND_NOT_PROCESSED"
    CHARGED_TWICE = "CHARGED_TWICE"
    NOT_RECOGNISED = "NOT_RECOGNISED"


class Choice(StrEnum):
    """What the shop should do about a dispute."""

    FIGHT = "FIGHT"
    ACCEPT = "ACCEPT"
    MORE_PROOF = "MORE_PROOF"


class Proof(StrEnum):
    """A kind of record that can answer a dispute."""

    DELIVERY_PROOF = "DELIVERY_PROOF"
    CUSTOMER_CHAT = "CUSTOMER_CHAT"
    STORE_POLICY = "STORE_POLICY"
    REFUND_RECORD = "REFUND_RECORD"
    BANK_STATEMENT = "BANK_STATEMENT"
    AUTHORISATION_LOG = "AUTHORISATION_LOG"
    INVOICE = "INVOICE"
    PAST_PAYMENTS = "PAST_PAYMENTS"


class NoRuleError(LookupError):
    """No rule covers this dispute, so a person has to look at it."""


class Rule(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    id: str
    network: str
    code: str
    reason: Reason
    title: str
    proof: tuple[Proof, ...] = Field(min_length=1)
    valid_from: date
    # The last day it holds. None means it is still in force.
    valid_to: date | None = None
    source: str
    checked_against_original: bool

    @model_validator(mode="after")
    def _ends_after_it_starts(self) -> Self:
        if self.valid_to is not None and self.valid_to < self.valid_from:
            raise ValueError(f"{self.id} ends before it starts")
        return self

    def is_for(self, network: str, code: str) -> bool:
        return self.network.casefold() == network.casefold() and self.code == code

    def covers(self, day: date) -> bool:
        return self.valid_from <= day and (
            self.valid_to is None or day <= self.valid_to
        )

    def overlaps(self, other: "Rule") -> bool:
        return self.is_for(other.network, other.code) and (
            self.covers(other.valid_from) or other.covers(self.valid_from)
        )


class Rulebook(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    version: str
    rules: tuple[Rule, ...]

    @model_validator(mode="after")
    def _at_most_one_rule_a_day(self) -> Self:
        for first, second in combinations(self.rules, 2):
            if first.id == second.id:
                raise ValueError(f"{first.id} is used twice")
            if first.overlaps(second):
                raise ValueError(f"{first.id} and {second.id} overlap")
        return self

    def pick(self, network: str | None, code: str | None, raised_at: datetime) -> Rule:
        """The one rule for this code on the day, in India, the dispute was raised."""
        if network is None or code is None:
            raise NoRuleError("the dispute has no network code")
        if raised_at.tzinfo is None:
            raise ValueError("raised_at needs a time zone")
        day = raised_at.astimezone(IST).date()
        rules = [rule for rule in self.rules if rule.is_for(network, code)]
        for rule in rules:
            if rule.covers(day):
                return rule
        if not rules:
            raise NoRuleError(f"no rule for {network} {code}")
        starts = min(rule.valid_from for rule in rules)
        if day < starts:
            raise NoRuleError(f"{network} {code} starts on {starts}, not by {day}")
        ended = max(
            rule.valid_to for rule in rules if rule.valid_to and rule.valid_to < day
        )
        raise NoRuleError(f"{network} {code} ended on {ended}, before {day}")


@cache
def load_rulebook() -> Rulebook:
    return Rulebook.model_validate(tomllib.loads(RULEBOOK_FILE.read_text("utf-8")))


class Disputed(Protocol):
    @property
    def network(self) -> str | None: ...

    @property
    def gateway_code(self) -> str | None: ...

    @property
    def created_at(self) -> datetime: ...


def complaint(dispute: Disputed) -> Reason | None:
    """What the customer says went wrong, or None if no rule knows the code."""
    try:
        rule = load_rulebook().pick(
            dispute.network, dispute.gateway_code, dispute.created_at
        )
    except NoRuleError:
        return None
    return rule.reason
