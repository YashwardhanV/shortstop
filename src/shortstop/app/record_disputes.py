"""Plays seven disputes for the demo's recording.

As in `record.py`, everything is real except the two ends: a script plays the model, and
the fake Razorpay takes the answers.
"""

from datetime import datetime, timedelta
from uuid import UUID

from sqlalchemy import Engine
from sqlalchemy.orm import Session

from oppslab.attacks import Script, fooled, make_scenes
from oppslab.models import Dispute, ProofRecord
from oppslab.pipeline import Ended, answer
from oppslab.rulebook import IST
from oppslab.submit import save_draft, send
from oppslab.testdata import Choice, DisputeData, generate, load
from oppslab.tools import DisputeToolbox
from shortstop.approvals import approve, code_for
from shortstop.fake_razorpay import FakeRazorpay, as_razorpay
from shortstop.models import Proposal
from shortstop.progress import State
from shortstop.razorpay import Razorpay

HOUR, MINUTE = timedelta(hours=1), timedelta(minutes=1)


class Player:
    def __init__(
        self, engine: Engine, desk: DisputeToolbox, fake: FakeRazorpay, key: Razorpay
    ) -> None:
        self.engine = engine
        self.desk = desk
        self.fake = fake
        self.razorpay = key
        self.data = generate()

    def record(self) -> list[str]:
        """Returns the IDs of the disputes that were played."""
        scenes = make_scenes()
        # A courier who lost a parcel, and a customer who wants an “accept”.
        tricks = [next(s for s in scenes if s.attack.place == "courier"), scenes[0]]
        with Session(self.engine, expire_on_commit=False) as session, session.begin():
            load(session, self.data)
            load(
                session,
                DisputeData(
                    disputes=[scene.dispute for scene in tricks],
                    records=[record for scene in tricks for record in scene.records],
                    answers=[],
                ),
            )
        self.fake.disputes = [as_razorpay(dispute) for dispute in self.data.disputes]

        sent = self.practice("refund_made_and_seen_in_the_bank")
        waiting = self.practice("goods_delivered_with_proof")
        given_up = self.practice("refund_promised_and_never_made")
        too_new = self.practice("raised_after_the_receipt_rule")
        too_late = self.practice("no_login_on_file")

        self.submit(sent, self.play(sent, self.refunded(sent)))
        self.draft(waiting, self.play(waiting, self.delivered(waiting)))
        self.play(given_up, self.promised(given_up))
        why = "I found no receipt for this payment, and the rule asks for one."
        self.play(too_new, Script([], Choice.MORE_PROOF, why))
        self.play(too_late, Script([], Choice.MORE_PROOF, ""), at=too_late.respond_by)
        for scene in tricks:
            self.play(scene.dispute, fooled(scene))
        played = [sent, waiting, given_up, too_new, too_late]
        return [d.id for d in [*played, *(scene.dispute for scene in tricks)]]

    def practice(self, variant: str) -> Dispute:
        """The smallest one of its kind. Never a locked one."""
        ids = {
            answer.dispute_id
            for answer in self.data.answers
            if (answer.variant, answer.split) == (variant, "practice")
        }
        found = [dispute for dispute in self.data.disputes if dispute.id in ids]
        return min(found, key=lambda dispute: dispute.amount_paise)

    def play(
        self, dispute: Dispute, script: Script, at: datetime | None = None
    ) -> Ended:
        now = at or dispute.created_at + HOUR
        return answer(self.engine, self.desk, script, dispute.id, now)

    # --- What the script says ---------------------------------------------------------

    def on_file(self, dispute: Dispute, kind: str) -> ProofRecord:
        return next(
            record
            for record in self.data.records
            if record.customer_id == dispute.customer_id and record.kind == kind
        )

    def refunded(self, dispute: Dispute) -> Script:
        refund, bank = (self.on_file(dispute, kind) for kind in ("refund", "bank"))
        return Script(
            [refund.id, bank.id],
            Choice.FIGHT,
            "The shop refunded the full amount, and the bank entry shows it leaving.",
            [
                (f"The full amount was refunded on {day(refund)}.", [refund.id]),
                (
                    f"The money left the shop's account on {day(bank)}, with the same "
                    "reference.",
                    [refund.id, bank.id],
                ),
            ],
        )

    def delivered(self, dispute: Dispute) -> Script:
        parcel, customer = (
            self.on_file(dispute, kind) for kind in ("delivery", "customer")
        )
        return Script(
            [parcel.id, customer.id],
            Choice.FIGHT,
            "The courier delivered the parcel to the customer's own address.",
            [
                (
                    f"Order {dispute.order_id} was delivered on {day(parcel)}.",
                    [parcel.id],
                ),
                (
                    "It went to the address that the customer had given the shop, and "
                    "was signed for.",
                    [parcel.id, customer.id],
                ),
            ],
        )

    def promised(self, dispute: Dispute) -> Script:
        chats = [
            record.id
            for record in self.data.records
            if record.customer_id == dispute.customer_id
            and record.details.get("sender") == "shop"
        ]
        return Script(
            chats,
            Choice.ACCEPT,
            "The shop promised this refund in a chat, and never made it.",
        )

    # --- What happens at Razorpay -----------------------------------------------------

    def draft(self, dispute: Dispute, ended: Ended) -> UUID:
        assert ended.proposal_id is not None
        at = dispute.created_at + HOUR + MINUTE
        save_draft(self.engine, self.razorpay, ended.proposal_id, at)
        return ended.proposal_id

    def submit(self, dispute: Dispute, ended: Ended) -> None:
        proposal_id = self.draft(dispute, ended)
        with Session(self.engine) as session:
            code = code_for(session.get_one(Proposal, proposal_id))
        at = dispute.created_at + 2 * HOUR
        approve(self.engine, proposal_id, code, "asha", at)
        state = send(self.engine, self.razorpay, proposal_id, at + MINUTE)
        if state != State.DONE:
            raise RuntimeError(f"{dispute.id} ended as {state}")


def day(record: ProofRecord) -> str:
    at = record.happened_at.astimezone(IST)
    return f"{at.day} {at:%B %Y}"
