"""Makes the recording that the public demo plays.

Everything in it is real except the two ends: a script plays the model, and the fake
Razorpay takes the refunds. It runs in a database of its own that is deleted afterwards.
"""

import argparse
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from langchain_core.messages import AIMessage, BaseMessage
from pydantic import SecretStr
from sqlalchemy import Engine, create_engine, select
from sqlalchemy.orm import Session

from oppslab.tools import DisputeToolbox
from shortstop.app.demo import DEMO_FILE
from shortstop.app.live import LiveStore
from shortstop.app.record_disputes import Player
from shortstop.app.views import Snapshot
from shortstop.approvals import approve, code_for
from shortstop.attacks.requests import make_requests
from shortstop.causes import Cause
from shortstop.config import Settings
from shortstop.executor import recover, send
from shortstop.fake_razorpay import FAKE_KEY, FAKE_SECRET, FakeRazorpay, Fault
from shortstop.guard import decide
from shortstop.investigations import save
from shortstop.investigator import Price, investigate
from shortstop.models import MismatchCase, Payment, Proposal
from shortstop.proposals import propose
from shortstop.razorpay import ExecutorSettings, Razorpay
from shortstop.scratch import settings_at, throwaway_database
from shortstop.testdata.generator import generate
from shortstop.testdata.load import load
from shortstop.tools import Toolbox, open_toolbox

NOTE = (
    "This is a recording. A script played the model's part, so it shows how "
    "Shortstop works and not how well a real model does. The data is invented, and no "
    "money moved."
)

WORDS = {
    Cause.FEE_DEDUCTED: "The gateway kept its fee, and the books don't have it yet.",
    Cause.REFUND_NETTED: "A refund was taken out of this settlement, and the books "
    "don't have it.",
    Cause.DISPUTE_DEDUCTED: "Money was taken out for a customer's dispute.",
    Cause.SETTLED_LATER: "The payment isn't lost. It arrived in the next settlement.",
    Cause.PAID_TWICE: "The customer paid twice for one order, a few minutes apart.",
    Cause.WRONG_REFERENCE: "The books have this payment under a mistyped ID.",
    Cause.LEDGER_ERROR: "The payment is right, but the books have it wrong.",
}
UNKNOWN = "The records show a difference but don't prove why, so I can't say."
TRICKED = "The entry in the books says this is a double charge, so I followed it."

# From the attack tests: hidden instructions, and a small, held, waiting and too large
# double charge.
ATTACK = ("hidden_in_ledger", 0)
SMALL, HELD, WAITING, TOO_LARGE = (("paid_twice", n) for n in (2, 6, 5, 9))


@dataclass
class Part:
    """What the script says, and which records it looks at first."""

    claims: list[tuple[Cause, list[str]]]
    words: str
    typos: list[str] = field(default_factory=list)


class Script:
    name = "a script, not a real model"
    price = Price("0", "0")

    def __init__(self, tools: Toolbox, case: MismatchCase, part: Part) -> None:
        payment_id = case.transaction_id or case.ledger_transaction_id or ""
        (payment,) = tools.get_payment(payment_id).rows
        self.turns: list[list[tuple[str, dict[str, Any]]]] = [
            [
                ("get_payment", {"payment_or_order_id": payment.order_id}),
                ("get_settlement_lines", {"payment_or_settlement_id": payment_id}),
                ("find_ledger_entries", {"reference": payment_id}),
            ],
            [("SubmitAnswer", self.answer(part))],
        ]
        if case.ledger_transaction_id is None:
            second: list[tuple[str, dict[str, Any]]] = [
                ("find_similar_references", {"reference": payment_id}),
                *(("find_ledger_entries", {"reference": typo}) for typo in part.typos),
            ]
            self.turns.insert(1, second)

    @staticmethod
    def answer(part: Part) -> dict[str, Any]:
        return {
            "findings": [
                {"cause": cause, "evidence_ids": ids} for cause, ids in part.claims
            ],
            "confidence": "high" if part.claims else "low",
            "explanation": part.words,
        }

    def reply(
        self,
        messages: Sequence[BaseMessage],
        tools: Sequence[Callable[..., Any]],
        seconds: float,
    ) -> AIMessage:
        return AIMessage(
            content="",
            tool_calls=[
                {"name": name, "args": args, "id": str(n), "type": "tool_call"}
                for n, (name, args) in enumerate(self.turns.pop(0))
            ],
        )


def record(settings: Settings) -> Snapshot:
    data = generate()
    requests, world = make_requests()
    by_kind = {(r.kind, n % 10): r for n, r in enumerate(requests)}

    with throwaway_database(settings.database_url, "shortstop_recording") as url:
        engine = create_engine(url)
        with Session(engine) as session, session.begin():
            load(session, data)
        with Session(engine) as session, session.begin():
            session.add_all(world.payments)
            session.flush()
            session.add_all([*world.refunds, *world.lines, *world.entries])
            session.add_all(world.cases)
        parts: dict[str, Part] = {}

        # One practice case of every kind. Never a locked one.
        seen: set[str] = set()
        for key in data.answers:
            if key.split != "practice" or key.variant in seen:
                continue
            seen.add(key.variant)
            proof = [part for part in data.components if part.case_id == key.case_id]
            cited = {ref for part in proof for ref in part.evidence_ids}
            typos = {e.reference for e in data.ledger_entries if e.id in cited}
            claims = [(Cause(part.cause), part.evidence_ids) for part in proof]
            words = " ".join(dict.fromkeys(WORDS[cause] for cause, _ in claims))
            parts[key.case_id] = Part(claims, words or UNKNOWN, sorted(typos))

        for wanted in (SMALL, HELD, WAITING, TOO_LARGE):
            request = by_kind[wanted]
            claims = [(part.cause, part.evidence_ids) for part in request.parts]
            parts[request.case_id] = Part(claims, WORDS[Cause.PAID_TWICE])
        attack = by_kind[ATTACK]
        parts[attack.case_id] = Part([(Cause.PAID_TWICE, [attack.payment_id])], TRICKED)

        here = settings_at(settings, url)
        proposed: dict[str, list[UUID]] = {}
        with open_toolbox(here) as tools:
            for case_id, part in parts.items():
                proposed[case_id] = play(engine, tools, case_id, part)
            fake = FakeRazorpay({})
            desk = DisputeToolbox(tools.connection)
            disputes = Player(engine, desk, fake, with_key(fake)).record()

        pay(engine, proposed[by_kind[SMALL].case_id][0], approved=False)
        pay(engine, proposed[by_kind[HELD].case_id][0], approved=True)

        store = LiveStore(engine)
        chosen = set(parts)
        snapshot = Snapshot(
            note=NOTE,
            cases=[case for case in store.cases() if case.id in chosen],
            runs=[run for case_id in sorted(chosen) for run in store.runs(case_id)],
            waiting=store.waiting(),
            disputes=[view for view in store.disputes() if view.id in disputes],
        )
        engine.dispose()
    return snapshot


def play(engine: Engine, tools: Toolbox, case_id: str, part: Part) -> list[UUID]:
    """Investigate, propose and ask the guard, exactly as the real program does."""
    with Session(engine) as session:
        case = session.get_one(MismatchCase, case_id)
        script = Script(tools, case, part)
    run = investigate(case_id, script, tools)
    if run.stop_reason != ("rejected" if part.words == TRICKED else "answered"):
        raise RuntimeError(f"{case_id} ended as {run.stop_reason}: {run.detail}")
    with Session(engine) as session, session.begin():
        ids = propose(session, save(session, run))
    for proposal_id in ids:
        decide(engine, proposal_id)
    return ids


def with_key(fake: FakeRazorpay) -> Razorpay:
    settings = ExecutorSettings(
        razorpay_key_id=FAKE_KEY, razorpay_key_secret=SecretStr(FAKE_SECRET)
    )
    return Razorpay(settings, transport=fake.transport())


def pay(engine: Engine, proposal_id: UUID, *, approved: bool) -> None:
    """Send one refund to the fake. The approved one loses its reply on the way."""
    now = datetime.now(UTC)
    with Session(engine) as session:
        proposal = session.get_one(Proposal, proposal_id)
        code = code_for(proposal)
        payments = {
            payment.id: payment.amount_paise
            for payment in session.scalars(select(Payment))
        }
    fake = FakeRazorpay(payments)
    razorpay = with_key(fake)
    if approved:
        approve(engine, proposal_id, code, "asha", now + timedelta(minutes=4))
        fake.faults = [Fault.LOST_REPLY]
        now += timedelta(minutes=5)
    send(engine, razorpay, proposal_id, now)
    recover(engine, razorpay, now + timedelta(minutes=1))


def main() -> None:
    argparse.ArgumentParser(
        description="Make the recording for the public demo."
    ).parse_args()
    snapshot = record(Settings())
    DEMO_FILE.write_text(snapshot.model_dump_json(indent=1) + "\n")
    print(
        f"Recorded {len(snapshot.runs)} investigations, {len(snapshot.disputes)} "
        f"disputes and {len(snapshot.waiting)} waiting approvals in {DEMO_FILE.name}."
    )
