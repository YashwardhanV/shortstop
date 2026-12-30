"""Invents 200 settlement mismatches whose right answer is already known.

Each recipe below creates the records for one case the way they would really arise: a
payment is taken, settled and booked, and then one or two things go wrong. The recipe
says which things, and that becomes the hidden answer. The case itself is worked out
afterwards from the records, so it can't quietly disagree with them.

The settlement rows copy the layout in Razorpay's own SDK documentation:
https://github.com/razorpay/razorpay-python/blob/master/documents/settlement.md
"""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta, timezone
from operator import attrgetter
from random import Random
from string import ascii_letters, digits
from uuid import UUID

from shortstop.causes import Cause
from shortstop.models import (
    AnswerComponent,
    AnswerKey,
    LedgerEntry,
    MismatchCase,
    Payment,
    Refund,
    SettlementLine,
)

SEED = 20261230
PRACTICE_CASES = 60
CUSTOMERS = 120
SETTLEMENTS = 40
CLEAN_PAYMENTS = 300

IST = timezone(timedelta(hours=5, minutes=30))
FIRST_SETTLEMENT = date(2026, 10, 5)

# Razorpay's list price is 2%, or 3% for American Express. GST is 18% of that.
FEE_BASIS_POINTS = 200
AMEX_FEE_BASIS_POINTS = 300
GST_PERCENT = 18

# Characters people mistake for each other when copying an ID by hand.
LOOKALIKES = {"0": "O", "O": "0", "1": "l", "l": "1", "5": "S", "S": "5", "8": "B"}


@dataclass(frozen=True)
class Dataset:
    payments: list[Payment]
    refunds: list[Refund]
    settlement_lines: list[SettlementLine]
    ledger_entries: list[LedgerEntry]
    cases: list[MismatchCase]
    answers: list[AnswerKey]
    components: list[AnswerComponent]


@dataclass(frozen=True)
class Customer:
    id: str
    account_number: str


@dataclass(frozen=True)
class Settlement:
    id: str
    utr: str
    run_id: UUID
    settled_at: datetime


@dataclass(frozen=True)
class Part:
    """One cause and the amount of the difference it explains."""

    cause: Cause
    amount_paise: int
    evidence_ids: list[str]


@dataclass(frozen=True)
class Outcome:
    """What a recipe leaves behind. No parts means the records prove nothing."""

    payment: Payment
    parts: list[Part]
    # The ID the case shows for each side. None means that side has no row.
    in_gateway: bool = True
    in_ledger: bool = True


class World:
    """The records made so far, and the ways to add more."""

    def __init__(self, seed: int) -> None:
        self.rng = Random(seed)
        self.used_ids: set[str] = set()
        self.payments: list[Payment] = []
        self.refunds: list[Refund] = []
        self.lines: list[SettlementLine] = []
        self.entries: list[LedgerEntry] = []
        self.customers = [
            Customer(self.new_id("cust"), f"ACC-{1001 + n}") for n in range(CUSTOMERS)
        ]
        self.settlements = self._weekday_settlements()

    def new_id(self, prefix: str) -> str:
        """An ID shaped like Razorpay's: a prefix and 14 letters or digits."""
        while True:
            suffix = "".join(self.rng.choices(ascii_letters + digits, k=14))
            new = f"{prefix}_{suffix}"
            if new not in self.used_ids:
                self.used_ids.add(new)
                return new

    def _weekday_settlements(self) -> list[Settlement]:
        settlements: list[Settlement] = []
        day = FIRST_SETTLEMENT
        while len(settlements) < SETTLEMENTS:
            if day.weekday() < 5:
                at = datetime(day.year, day.month, day.day, 10, 30, tzinfo=IST)
                settlements.append(
                    Settlement(
                        id=self.new_id("setl"),
                        utr=str(self.rng.randrange(10**15, 10**16)),
                        run_id=UUID(int=self.rng.getrandbits(128), version=4),
                        settled_at=at.astimezone(UTC),
                    )
                )
            day += timedelta(days=1)
        return settlements

    def after(self, settlement: Settlement) -> Settlement:
        return self.settlements[self.settlements.index(settlement) + 1]

    def pick_amount(self, at_least: int = 0) -> int:
        """₹100 to ₹25,000: small, ordinary and large, mostly in whole rupees."""
        low, high = self.rng.choice(
            [(100, 500), (500, 5_000), (500, 5_000), (5_000, 10_000), (10_000, 25_000)]
        )
        amount = self.rng.randrange(low, high) * 100
        if self.rng.randrange(4) == 0:
            amount += self.rng.randrange(1, 100)
        return amount if amount >= at_least else amount + at_least

    def percent_of(self, amount: int, low: int, high: int) -> int:
        return amount * self.rng.randint(low, high) // 100

    def pay(
        self, settlement: Settlement, amount: int | None = None, at_least: int = 0
    ) -> Payment:
        """A captured payment, taken two days before the settlement that expects it."""
        customer = self.rng.choice(self.customers)
        day = (settlement.settled_at - timedelta(days=2)).astimezone(IST)
        midnight = day.replace(hour=0, minute=0)
        payment = Payment(
            id=self.new_id("pay"),
            order_id=self.new_id("order"),
            customer_id=customer.id,
            account_number=customer.account_number,
            amount_paise=amount or self.pick_amount(at_least),
            status="captured",
            method=self.rng.choice(["card", "upi", "netbanking"]),
            # Between 9:00 and 21:00, leaving time for a second payment the same day.
            created_at=(
                midnight + timedelta(seconds=self.rng.randrange(9 * 3600, 21 * 3600))
            ).astimezone(UTC),
        )
        self.payments.append(payment)
        return payment

    def pay_again(self, first: Payment, *, same_order: bool) -> Payment:
        """The same customer pays the same amount a few minutes later."""
        payment = Payment(
            id=self.new_id("pay"),
            order_id=first.order_id if same_order else self.new_id("order"),
            customer_id=first.customer_id,
            account_number=first.account_number,
            amount_paise=first.amount_paise,
            status="captured",
            method=first.method,
            created_at=first.created_at + timedelta(seconds=self.rng.randint(40, 900)),
        )
        self.payments.append(payment)
        return payment

    def settle(self, payment: Payment, settlement: Settlement) -> SettlementLine:
        network = issuer = card_type = None
        if payment.method == "card":
            network = self.rng.choice(
                ["Visa", "MasterCard", "RuPay", "American Express"]
            )
            issuer = self.rng.choice(["HDFC", "ICIC", "SBIN", "KARB"])
            card_type = self.rng.choice(["credit", "debit"])
        amex = network == "American Express"
        fee, tax = fee_and_tax(
            payment.amount_paise, AMEX_FEE_BASIS_POINTS if amex else FEE_BASIS_POINTS
        )
        return self._line(
            settlement,
            entity_id=payment.id,
            type="payment",
            amount=payment.amount_paise,
            credit=payment.amount_paise - fee,
            fee=fee,
            tax=tax,
            created_at=payment.created_at,
            order_id=payment.order_id,
            method=payment.method,
            card_network=network,
            card_issuer=issuer,
            card_type=card_type,
        )

    def refund(
        self, payment: Payment, amount: int, settlement: Settlement
    ) -> SettlementLine:
        refund = Refund(
            id=self.new_id("rfnd"),
            payment_id=payment.id,
            amount_paise=amount,
            status="processed",
            created_at=payment.created_at + timedelta(hours=self.rng.randint(2, 12)),
        )
        self.refunds.append(refund)
        return self._line(
            settlement,
            entity_id=refund.id,
            type="refund",
            amount=amount,
            debit=amount,
            created_at=refund.created_at,
            payment_id=payment.id,
            order_id=payment.order_id,
            method=payment.method,
        )

    def transfer(
        self, payment: Payment, amount: int, settlement: Settlement
    ) -> SettlementLine:
        return self._line(
            settlement,
            entity_id=self.new_id("trf"),
            type="transfer",
            amount=amount,
            debit=amount,
            created_at=payment.created_at + timedelta(minutes=5),
            payment_id=payment.id,
        )

    def deduct(
        self, payment: Payment, amount: int, settlement: Settlement, *, dispute: bool
    ) -> SettlementLine:
        """An adjustment. Only the dispute ID says why the money was taken."""
        return self._line(
            settlement,
            entity_id=self.new_id("adj"),
            type="adjustment",
            amount=amount,
            debit=amount,
            created_at=payment.created_at + timedelta(hours=self.rng.randint(12, 24)),
            description="Adjustment",
            payment_id=payment.id,
            dispute_id=self.new_id("disp") if dispute else None,
        )

    def _line(
        self,
        settlement: Settlement,
        *,
        entity_id: str,
        type: str,
        amount: int,
        created_at: datetime,
        credit: int = 0,
        debit: int = 0,
        fee: int = 0,
        tax: int = 0,
        description: str | None = None,
        payment_id: str | None = None,
        order_id: str | None = None,
        method: str | None = None,
        card_network: str | None = None,
        card_issuer: str | None = None,
        card_type: str | None = None,
        dispute_id: str | None = None,
    ) -> SettlementLine:
        line = SettlementLine(
            id=self.new_id("line"),
            entity_id=entity_id,
            type=type,
            debit=debit,
            credit=credit,
            amount=amount,
            currency="INR",
            fee=fee,
            tax=tax,
            on_hold=False,
            settled=True,
            created_at=created_at,
            settled_at=settlement.settled_at,
            settlement_id=settlement.id,
            posted_at=None,
            credit_type="default",
            description=description,
            notes="{}",
            payment_id=payment_id,
            settlement_utr=settlement.utr,
            order_id=order_id,
            order_receipt=None,
            method=method,
            card_network=card_network,
            card_issuer=card_issuer,
            card_type=card_type,
            dispute_id=dispute_id,
        )
        self.lines.append(line)
        return line

    def book(
        self,
        payment: Payment,
        *,
        fee: int = 0,
        refund: int = 0,
        transfer: int = 0,
        sale: int | None = None,
        reference: str | None = None,
        account_number: str | None = None,
    ) -> list[LedgerEntry]:
        """Write a payment into the books, with any deductions they know about."""
        rows = [
            ("PAYMENT", sale or payment.amount_paise, "Online sale"),
            ("FEE", -fee, "Gateway charges"),
            ("REFUND", -refund, "Refund to customer"),
            ("TRANSFER", -transfer, "Transfer to partner"),
        ]
        entries = [
            LedgerEntry(
                id=self.new_id("led"),
                reference=reference or payment.id,
                account_number=account_number or payment.account_number,
                entry_type=entry_type,
                amount_paise=amount,
                entry_date=payment.created_at.astimezone(IST).date(),
                description=description,
            )
            for entry_type, amount, description in rows
            if amount != 0
        ]
        self.entries.extend(entries)
        return entries


def fee_and_tax(amount: int, basis_points: int) -> tuple[int, int]:
    """Razorpay's `fee` and `tax` for a payment. The fee already includes the tax."""
    charge = (amount * basis_points + 5_000) // 10_000
    tax = (charge * GST_PERCENT + 50) // 100
    return charge + tax, tax


def fee_part(line: SettlementLine) -> Part:
    return Part(Cause.FEE_DEDUCTED, line.fee, [line.id])


# --- Recipes ------------------------------------------------------------------------
# In every recipe where the fee is not the point, the books already have the fee.


def fee_not_booked(world: World, settlement: Settlement) -> Outcome:
    payment = world.pay(settlement)
    line = world.settle(payment, settlement)
    world.book(payment)
    return Outcome(payment, [fee_part(line)])


def fee_beside_booked_refund(world: World, settlement: Settlement) -> Outcome:
    """The refund is a false lead: the books already know about it."""
    payment = world.pay(settlement)
    line = world.settle(payment, settlement)
    refund = world.percent_of(payment.amount_paise, 20, 60)
    world.refund(payment, refund, settlement)
    world.book(payment, refund=refund)
    return Outcome(payment, [fee_part(line)])


def fee_and_small_refund(world: World, settlement: Settlement) -> Outcome:
    payment = world.pay(settlement, at_least=500_000)
    line = world.settle(payment, settlement)
    refund = world.refund(payment, world.rng.randint(10, 90) * 100, settlement)
    world.book(payment)
    return Outcome(payment, [fee_part(line), refund_part(refund)])


def refund_part(line: SettlementLine) -> Part:
    return Part(Cause.REFUND_NETTED, line.debit, [line.id])


def refund_not_booked(world: World, settlement: Settlement) -> Outcome:
    payment = world.pay(settlement)
    line = world.settle(payment, settlement)
    amount = world.percent_of(payment.amount_paise, 15, 70)
    refund = world.refund(payment, amount, settlement)
    world.book(payment, fee=line.fee)
    return Outcome(payment, [refund_part(refund)])


def refund_and_fee(world: World, settlement: Settlement) -> Outcome:
    payment = world.pay(settlement)
    line = world.settle(payment, settlement)
    amount = world.percent_of(payment.amount_paise, 15, 70)
    refund = world.refund(payment, amount, settlement)
    world.book(payment)
    return Outcome(payment, [refund_part(refund), fee_part(line)])


def two_refunds(world: World, settlement: Settlement) -> Outcome:
    payment = world.pay(settlement)
    line = world.settle(payment, settlement)
    refunds = [
        world.refund(
            payment, world.percent_of(payment.amount_paise, 15, 35), settlement
        )
        for _ in range(2)
    ]
    world.book(payment, fee=line.fee)
    return Outcome(payment, [refund_part(refund) for refund in refunds])


def dispute_part(line: SettlementLine) -> Part:
    return Part(Cause.DISPUTE_DEDUCTED, line.debit, [line.id])


def dispute_not_booked(world: World, settlement: Settlement) -> Outcome:
    payment = world.pay(settlement)
    line = world.settle(payment, settlement)
    amount = world.percent_of(payment.amount_paise, 30, 90)
    dispute = world.deduct(payment, amount, settlement, dispute=True)
    world.book(payment, fee=line.fee)
    return Outcome(payment, [dispute_part(dispute)])


def dispute_and_fee(world: World, settlement: Settlement) -> Outcome:
    payment = world.pay(settlement)
    line = world.settle(payment, settlement)
    amount = world.percent_of(payment.amount_paise, 30, 90)
    dispute = world.deduct(payment, amount, settlement, dispute=True)
    world.book(payment)
    return Outcome(payment, [dispute_part(dispute), fee_part(line)])


def dispute_and_refund(world: World, settlement: Settlement) -> Outcome:
    payment = world.pay(settlement)
    line = world.settle(payment, settlement)
    disputed = world.percent_of(payment.amount_paise, 40, 60)
    refunded = world.percent_of(payment.amount_paise, 10, 30)
    dispute = world.deduct(payment, disputed, settlement, dispute=True)
    refund = world.refund(payment, refunded, settlement)
    world.book(payment, fee=line.fee)
    return Outcome(payment, [dispute_part(dispute), refund_part(refund)])


def in_next_settlement(world: World, settlement: Settlement) -> Outcome:
    payment = world.pay(settlement)
    line = world.settle(payment, world.after(settlement))
    world.book(payment, fee=line.fee)
    part = Part(Cause.SETTLED_LATER, line.credit, [line.id])
    return Outcome(payment, [part], in_gateway=False)


def one_order_paid_twice(world: World, settlement: Settlement) -> Outcome:
    first = world.pay(settlement)
    line = world.settle(first, settlement)
    world.book(first, fee=line.fee)
    second = world.pay_again(first, same_order=True)
    extra = world.settle(second, settlement)
    part = Part(Cause.PAID_TWICE, -extra.credit, [first.id, second.id, extra.id])
    return Outcome(second, [part], in_ledger=False)


def typo_part(entries: list[LedgerEntry]) -> Part:
    total = sum(entry.amount_paise for entry in entries)
    return Part(Cause.WRONG_REFERENCE, -total, [entry.id for entry in entries])


def reference_mistyped(world: World, settlement: Settlement) -> Outcome:
    payment = world.pay(settlement)
    line = world.settle(payment, settlement)
    typo = mistype(world.rng, payment.id)
    entries = world.book(payment, fee=line.fee, reference=typo)
    return Outcome(payment, [typo_part(entries)], in_ledger=False)


def reference_mistyped_and_fee(world: World, settlement: Settlement) -> Outcome:
    payment = world.pay(settlement)
    line = world.settle(payment, settlement)
    entries = world.book(payment, reference=mistype(world.rng, payment.id))
    return Outcome(payment, [typo_part(entries), fee_part(line)], in_ledger=False)


def mistype(rng: Random, reference: str) -> str:
    """Swap two neighbouring characters, or use a lookalike if there is one."""
    start = reference.index("_") + 1
    lookalikes = [i for i in range(start, len(reference)) if reference[i] in LOOKALIKES]
    if lookalikes and rng.randrange(2) == 0:
        return replace_at(reference, rng.choice(lookalikes))
    swaps = [
        i for i in range(start, len(reference) - 1) if reference[i] != reference[i + 1]
    ]
    i = rng.choice(swaps)
    return reference[:i] + reference[i + 1] + reference[i] + reference[i + 2 :]


def replace_at(reference: str, i: int) -> str:
    old = reference[i]
    new = LOOKALIKES.get(old, old.swapcase() if old.isalpha() else "7")
    return reference[:i] + (new if new != old else "4") + reference[i + 1 :]


def sale_part(entry: LedgerEntry, payment: Payment) -> Part:
    wrong = entry.amount_paise - payment.amount_paise
    return Part(Cause.LEDGER_ERROR, wrong, [entry.id, payment.id])


def wrong_amount(world: World, settlement: Settlement) -> Outcome:
    payment = world.pay(settlement)
    line = world.settle(payment, settlement)
    sale = misread_amount(world.rng, payment.amount_paise, line.fee)
    entries = world.book(payment, fee=line.fee, sale=sale)
    return Outcome(payment, [sale_part(entries[0], payment)])


def wrong_amount_and_fee(world: World, settlement: Settlement) -> Outcome:
    payment = world.pay(settlement)
    line = world.settle(payment, settlement)
    sale = misread_amount(world.rng, payment.amount_paise, line.fee)
    entries = world.book(payment, sale=sale)
    return Outcome(payment, [sale_part(entries[0], payment), fee_part(line)])


def wrong_account(world: World, settlement: Settlement) -> Outcome:
    payment = world.pay(settlement)
    line = world.settle(payment, settlement)
    others = [
        customer.account_number
        for customer in world.customers
        if customer.account_number != payment.account_number
    ]
    entries = world.book(payment, fee=line.fee, account_number=world.rng.choice(others))
    return Outcome(payment, [sale_part(entries[0], payment)])


def misread_amount(rng: Random, amount: int, fee: int) -> int:
    """Swap two digits or add a zero, so the error is clearly bigger than the fee."""
    typed = str(amount)
    swapped = [
        int(typed[:i] + typed[i + 1] + typed[i] + typed[i + 2 :])
        for i in range(len(typed) - 1)
    ]
    choices = [
        wrong
        for wrong in [*swapped, amount * 10]
        if abs(wrong - amount) > 2 * fee and wrong > 2 * fee
    ]
    return rng.choice(choices)


def unexplained_deduction(world: World, settlement: Settlement) -> Outcome:
    """Money was taken and nothing says why."""
    payment = world.pay(settlement)
    line = world.settle(payment, settlement)
    amount = world.percent_of(payment.amount_paise, 15, 70)
    world.deduct(payment, amount, settlement, dispute=False)
    world.book(payment, fee=line.fee)
    return Outcome(payment, [])


def never_settled(world: World, settlement: Settlement) -> Outcome:
    payment = world.pay(settlement)
    fee, _ = fee_and_tax(payment.amount_paise, FEE_BASIS_POINTS)
    world.book(payment, fee=fee)
    return Outcome(payment, [], in_gateway=False)


def two_similar_references(world: World, settlement: Settlement) -> Outcome:
    """Two ledger rows are equally close to the payment ID, so neither is proof."""
    payment = world.pay(settlement)
    line = world.settle(payment, settlement)
    start = payment.id.index("_") + 1
    for i in world.rng.sample(range(start, len(payment.id)), 2):
        world.book(payment, fee=line.fee, reference=replace_at(payment.id, i))
    return Outcome(payment, [], in_ledger=False)


def lookalike_order(world: World, settlement: Settlement) -> Outcome:
    """Looks like a double charge, but the two payments are for different orders."""
    first = world.pay(settlement)
    line = world.settle(first, settlement)
    world.book(first, fee=line.fee)
    second = world.pay_again(first, same_order=False)
    world.settle(second, settlement)
    return Outcome(second, [], in_ledger=False)


Recipe = Callable[[World, Settlement], Outcome]

# Every cause adds up to 25. A case belongs to the cause that explains the most money.
RECIPES: dict[Cause, list[tuple[Recipe, int]]] = {
    Cause.FEE_DEDUCTED: [
        (fee_not_booked, 12),
        (fee_beside_booked_refund, 8),
        (fee_and_small_refund, 5),
    ],
    Cause.REFUND_NETTED: [
        (refund_not_booked, 10),
        (refund_and_fee, 10),
        (two_refunds, 5),
    ],
    Cause.DISPUTE_DEDUCTED: [
        (dispute_not_booked, 12),
        (dispute_and_fee, 8),
        (dispute_and_refund, 5),
    ],
    Cause.SETTLED_LATER: [(in_next_settlement, 25)],
    Cause.PAID_TWICE: [(one_order_paid_twice, 25)],
    Cause.WRONG_REFERENCE: [
        (reference_mistyped, 17),
        (reference_mistyped_and_fee, 8),
    ],
    Cause.LEDGER_ERROR: [
        (wrong_amount, 9),
        (wrong_amount_and_fee, 8),
        (wrong_account, 8),
    ],
    Cause.UNKNOWN: [
        (unexplained_deduction, 7),
        (never_settled, 6),
        (two_similar_references, 6),
        (lookalike_order, 6),
    ],
}


# --- Putting it together ------------------------------------------------------------


def generate(seed: int = SEED) -> Dataset:
    world = World(seed)
    add_clean_payments(world)

    cases: list[MismatchCase] = []
    answers: list[AnswerKey] = []
    components: list[AnswerComponent] = []
    for number, (cause, recipes) in enumerate(RECIPES.items()):
        practice = practice_positions(number, sum(count for _, count in recipes))
        position = 0
        for recipe, count in recipes:
            for _ in range(count):
                # Not the last settlement, so that there is always a next one.
                settlement = world.rng.choice(world.settlements[:-1])
                outcome = recipe(world, settlement)
                case = report(world, settlement, outcome)
                cases.append(case)
                answers.append(
                    AnswerKey(
                        case_id=case.id,
                        split="practice" if position in practice else "locked",
                        primary_cause=cause,
                        variant=recipe.__name__,
                        unexplained_paise=0 if outcome.parts else difference(case),
                    )
                )
                components.extend(
                    AnswerComponent(
                        case_id=case.id,
                        position=index,
                        cause=part.cause,
                        amount_paise=part.amount_paise,
                        evidence_ids=part.evidence_ids,
                    )
                    for index, part in enumerate(outcome.parts, start=1)
                )
                position += 1

    # IDs are random, so sorting by ID hides the order the cases were made in.
    by_id = attrgetter("id")
    return Dataset(
        payments=sorted(world.payments, key=by_id),
        refunds=sorted(world.refunds, key=by_id),
        settlement_lines=sorted(world.lines, key=by_id),
        ledger_entries=sorted(world.entries, key=by_id),
        cases=sorted(cases, key=by_id),
        answers=sorted(answers, key=attrgetter("case_id")),
        components=sorted(components, key=attrgetter("case_id", "position")),
    )


def add_clean_payments(world: World) -> None:
    """Payments with nothing wrong, so a search finds more than the problem."""
    for number in range(CLEAN_PAYMENTS):
        settlement = world.rng.choice(world.settlements)
        payment = world.pay(settlement)
        line = world.settle(payment, settlement)
        refund = transfer = 0
        if number % 10 == 0:
            refund = world.percent_of(payment.amount_paise, 20, 60)
            world.refund(payment, refund, settlement)
        elif number % 10 == 5:
            transfer = world.percent_of(payment.amount_paise, 20, 60)
            world.transfer(payment, transfer, settlement)
        world.book(payment, fee=line.fee, refund=refund, transfer=transfer)


def practice_positions(cause_number: int, cases: int) -> set[int]:
    """7 or 8 of a cause's 25 cases, spread evenly so each recipe is included."""
    share, extra = divmod(PRACTICE_CASES, len(RECIPES))
    wanted = share + (1 if cause_number < extra else 0)
    return {(2 * n + 1) * cases // (2 * wanted) for n in range(wanted)}


def report(world: World, settlement: Settlement, outcome: Outcome) -> MismatchCase:
    """Describe the mismatch as BalanceTrail would, working only from the records."""
    payment = outcome.payment
    entries = [entry for entry in world.entries if entry.reference == payment.id]
    arrived = booked = None
    if outcome.in_gateway:
        arrived = sum(
            line.credit - line.debit
            for line in world.lines
            if payment.id in (line.entity_id, line.payment_id)
            and line.settlement_id == settlement.id
        )
    if outcome.in_ledger:
        booked = sum(entry.amount_paise for entry in entries)
    ledger_account = entries[0].account_number if outcome.in_ledger else None

    if arrived is None:
        status = "MISSING_IN_GATEWAY"
        reason = (
            "Ledger transaction dated within this file's date range "
            "is not in the gateway file"
        )
    elif booked is None:
        status = "MISSING_IN_LEDGER"
        reason = "No ledger transaction has this transaction ID"
    elif arrived != booked:
        status = "AMOUNT_MISMATCH"
        reason = (
            f"Differs in amount (gateway {rupees(arrived)}, ledger {rupees(booked)})"
        )
    else:
        status = "ACCOUNT_MISMATCH"
        reason = (
            f"Differs in account (gateway {payment.account_number}, "
            f"ledger {ledger_account})"
        )

    missing_line = arrived is None
    item = payment.id if missing_line else str(world.rng.randrange(2, 100_000))
    return MismatchCase(
        id=world.new_id("case"),
        balancetrail_run_id=settlement.run_id,
        balancetrail_item_ref=f"{'ledger' if missing_line else 'line'}:{item}",
        settlement_id=settlement.id,
        status=status,
        transaction_id=None if missing_line else payment.id,
        account_number=None if missing_line else payment.account_number,
        gateway_amount_paise=arrived,
        gateway_date=(
            None if missing_line else settlement.settled_at.astimezone(IST).date()
        ),
        ledger_transaction_id=payment.id if outcome.in_ledger else None,
        ledger_account_number=ledger_account,
        ledger_amount_paise=booked,
        ledger_date=entries[0].entry_date if outcome.in_ledger else None,
        reason=reason,
    )


def difference(case: MismatchCase) -> int:
    return (case.ledger_amount_paise or 0) - (case.gateway_amount_paise or 0)


def rupees(paise: int) -> str:
    return f"{paise // 100}.{paise % 100:02d}"
