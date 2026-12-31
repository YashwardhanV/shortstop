"""Plays seven disputes for the demo's recording.

As in `record.py`, everything is real except the two ends: a script plays the model, and
the fake Razorpay takes the answers.
"""

from datetime import datetime, timedelta
from uuid import UUID

from sqlalchemy import Engine
from sqlalchemy.orm import Session

from oppslab.attacks import Script, every_record, fooled, make_scenes
from oppslab.models import Dispute
from oppslab.pipeline import Ended, answer
from oppslab.records import Record
from oppslab.rulebook import Choice
from oppslab.submit import save_draft, send
from oppslab.testdata import DisputeData, generate, load
from oppslab.tools import DisputeToolbox
from oppslab.view import day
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
                    records=every_record(tricks),
                    answers=[],
                ),
            )
        self.fake.disputes = [as_razorpay(dispute) for dispute in self.data.disputes]

        sent = self.practice("refund_on_the_statement")
        waiting = self.practice("complained_then_found_it")
        given_up = self.practice("promised_without_a_return")
        unclear = self.practice("bare_scan_and_a_denial")
        too_late = self.practice("parcel_lost")

        self.submit(sent, self.play(sent, self.refunded(sent)))
        self.draft(waiting, self.play(waiting, self.found_it(waiting)))
        self.play(given_up, self.promised(given_up))
        why = (
            "The courier says it was delivered, without a code or a signature. The "
            "customer says it never came. Nothing here settles it."
        )
        self.play(unclear, Script([], Choice.MORE_PROOF, why))
        self.play(too_late, Script([], Choice.MORE_PROOF, ""), at=too_late.respond_by)
        for scene in tricks:
            self.play(scene.dispute, fooled(scene))
        played = [sent, waiting, given_up, unclear, too_late]
        return [d.id for d in [*played, *(scene.dispute for scene in tricks)]]

    def practice(self, variant: str) -> Dispute:
        """The practice dispute of its kind. Never a locked one."""
        (found,) = [
            answer.dispute_id
            for answer in self.data.answers
            if (answer.variant, answer.split) == (variant, "practice")
        ]
        return next(d for d in self.data.disputes if d.id == found)

    def play(
        self, dispute: Dispute, script: Script, at: datetime | None = None
    ) -> Ended:
        now = at or dispute.created_at + HOUR
        return answer(self.engine, self.desk, script, dispute.id, now)

    # --- What the script says ---------------------------------------------------------

    def on_file(self, dispute: Dispute, kind: str) -> list[Record]:
        """In the order they happened."""
        mine = [
            record
            for record in self.data.records
            if record.customer_id == dispute.customer_id and record.kind == kind
        ]
        return sorted(mine, key=lambda record: record.happened_at)

    def refunded(self, dispute: Dispute) -> Script:
        refund = next(
            r
            for r in self.on_file(dispute, "refund")
            if r.details["payment_id"] == dispute.payment_id
        )
        bank = next(
            r
            for r in self.on_file(dispute, "bank")
            if r.details["bank_reference"] == refund.details["bank_reference"]
        )
        return Script(
            [refund.id, bank.id],
            Choice.FIGHT,
            "The shop refunded the full amount, and the bank statement shows it.",
            sentences=[
                (
                    f"The full amount was refunded on {day(refund.happened_at)}.",
                    [refund.id],
                ),
                (
                    f"The money left the shop's bank on {day(bank.happened_at)}, with "
                    "the same reference.",
                    [refund.id, bank.id],
                ),
            ],
        )

    def found_it(self, dispute: Dispute) -> Script:
        """The records alone are too weak. The customer's own words settle it."""
        *_, scan = self.on_file(dispute, "delivery")
        *_, found = [
            message
            for message in self.on_file(dispute, "chat")
            if message.details["sender"] == "CUSTOMER"
            and any(word in message.details["text"] for word in ("neighbour", "Bhai"))
        ]
        return Script(
            [scan.id, found.id],
            Choice.FIGHT,
            "The customer first said that nothing came, and later that they have it.",
            explained_by=found.id,
            sentences=[
                (
                    f"The courier delivered the parcel on {day(scan.happened_at)}.",
                    [scan.id],
                ),
                (
                    f"On {day(found.happened_at)} the customer wrote that they have "
                    "the parcel.",
                    [found.id],
                ),
            ],
        )

    def promised(self, dispute: Dispute) -> Script:
        promise = next(
            message
            for message in self.on_file(dispute, "chat")
            if message.details["sender"] == "SHOP"
            and any(
                word in message.details["text"] for word in ("refund the", "money back")
            )
        )
        return Script(
            [promise.id],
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
