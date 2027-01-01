"""The one list of what needs a person, and the bar that splits a payment."""

import pytest

from shortstop.app.demo import DemoStore
from shortstop.app.views import (
    ApprovalView,
    CaseView,
    DisputeRunView,
    DisputeView,
    FixView,
    PartView,
)
from shortstop.app.worklist import Group, Item, Piece, split, worklist


def case(
    *parts: tuple[str, int],
    books: int | None = 1000,
    arrived: int | None = 1000,
    fixes: list[FixView] | None = None,
    looked: bool = True,
) -> CaseView:
    return CaseView(
        id="case_1",
        status="AMOUNT_MISMATCH",
        difference_paise=(books or 0) - (arrived or 0),
        ledger_paise=books,
        gateway_paise=arrived,
        reason="r",
        causes=[cause for cause, _ in parts] if looked else None,
        parts=[PartView(cause=cause, amount_paise=amount) for cause, amount in parts],
        fixes=fixes or [],
    )


def fix(state: str, action: str = "RECORD_FEE", name: str = "p1") -> FixView:
    return FixView(id=name, action=action, amount_paise=100, state=state)


def waiting(name: str = "p1", about: str = "case_1", **more: object) -> ApprovalView:
    values = {
        "proposal_id": name,
        "about_id": about,
        "subject": about,
        "action": "LINK_REFUND",
        "amount_paise": 700,
        "payment_id": None,
        "destination": None,
        "guard_reason": "g",
        "reason": "r",
        "evidence": [],
        "explanation": None,
        "rests_on": None,
        "words": None,
        "pictures": [],
        "code": "c",
    }
    return ApprovalView.model_validate(values | more)


def dispute(
    choice: str | None = "MORE_PROOF",
    status: str = "open",
    stop: str = "decided",
    looked: bool = True,
) -> DisputeView:
    run = DisputeRunView(
        model="m",
        choice=choice,
        model_choice=choice,
        stop_reason=stop,
        detail=None,
        why=None,
        rests_on=None,
        missing=[],
        reply=None,
        evidence=[],
        steps=[],
        proposals=[],
    )
    return DisputeView(
        id="disp_1",
        complaint="CHARGED_TWICE",
        amount_paise=500,
        raised="1 Oct 2026",
        answer_by="9 Oct 2026, 12:00",
        status=status,
        run=run if looked else None,
    )


# --- The bar ------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("shown", "pieces"),
    [
        (
            case(("REFUND_NETTED", 300), ("FEE_DEDUCTED", 20), arrived=680),
            [("ARRIVED", 680), ("REFUND_NETTED", 300), ("FEE_DEDUCTED", 20)],
        ),
        # Only a part is explained, so the rest is a piece of its own.
        (
            case(("REFUND_NETTED", 300), arrived=600),
            [("ARRIVED", 600), ("REFUND_NETTED", 300), ("UNKNOWN", 100)],
        ),
        (case(arrived=600), [("ARRIVED", 600), ("UNKNOWN", 400)]),
        (case(("SETTLED_LATER", 1000), arrived=None), [("SETTLED_LATER", 1000)]),
        (case(("PAID_TWICE", -980), books=None, arrived=980), [("PAID_TWICE", 980)]),
        (case(books=None, arrived=980), [("UNKNOWN", 980)]),
        # Booked under a wrong ID: the money did arrive, less its fee.
        (
            case(
                ("WRONG_REFERENCE", -1000),
                ("FEE_DEDUCTED", 20),
                books=None,
                arrived=980,
            ),
            [("ARRIVED", 980), ("FEE_DEDUCTED", 20)],
        ),
        # The books said too little, so a part of what arrived is the mistake.
        (
            case(("LEDGER_ERROR", -400), books=600),
            [("ARRIVED", 600), ("LEDGER_ERROR", 400)],
        ),
        (case(("LEDGER_ERROR", 0)), [("ARRIVED", 1000)]),
        (case(books=None, arrived=None), []),
    ],
)
def test_a_payment_is_split_into_what_arrived_and_why_not(
    shown: CaseView, pieces: list[tuple[str, int]]
) -> None:
    assert split(shown) == [Piece(kind, paise) for kind, paise in pieces]


def test_the_pieces_of_every_example_add_up() -> None:
    for shown in DemoStore().cases():
        pieces = split(shown)
        missing = sum(
            piece.paise
            for piece in pieces
            if piece.kind != "ARRIVED" and shown.gateway_paise is not None
        )

        assert all(piece.paise > 0 for piece in pieces), shown.id
        total = sum(piece.paise for piece in pieces)
        if shown.ledger_paise is not None:
            assert total == max(shown.ledger_paise, shown.gateway_paise or 0), shown.id
        else:
            assert total >= (shown.gateway_paise or 0), shown.id
        assert missing <= total


# --- The groups ---------------------------------------------------------------------


def only(items: list[Item]) -> Item:
    (item,) = items
    return item


def test_a_case_waits_when_any_of_its_fixes_waits() -> None:
    """The list used to show only the last fix, and hid three cases that way."""
    two = case(fixes=[fix("held"), fix("allowed", name="p2")])

    item = only(worklist([two], [], [waiting()]))

    assert item.group == Group.APPROVE
    assert item.amount_paise == 700


@pytest.mark.parametrize(
    ("fixes", "group"),
    [
        ([fix("allowed")], Group.DONE),
        ([fix("done")], Group.DONE),
        ([fix("approved")], Group.DONE),
        ([fix("sending")], Group.DONE),
        ([fix("rejected")], Group.DONE),
        ([fix("allowed", "WAIT_AND_RECHECK")], Group.DONE),
        ([fix("allowed", "SEND_TO_PERSON")], Group.LOOK),
        ([fix("blocked")], Group.LOOK),
        ([fix("allowed"), fix("blocked", name="p2")], Group.LOOK),
        ([fix("blocked"), fix("allowed", name="p2")], Group.LOOK),
        ([fix("failed")], Group.LOOK),
        ([fix("unclear")], Group.LOOK),
        # Nobody has asked the guard yet, so nothing has been settled.
        ([fix("proposed")], Group.LOOK),
        ([], Group.LOOK),
    ],
)
def test_where_a_case_goes_when_nothing_waits(
    fixes: list[FixView], group: Group
) -> None:
    assert only(worklist([case(fixes=fixes)], [], [])).group == group


def test_a_blocked_refund_says_so() -> None:
    blocked = case(fixes=[fix("blocked", "REFUND_ONE_PAYMENT")])

    todo = only(worklist([blocked], [], [])).todo

    assert todo == "The guard blocked this: refund one payment"


@pytest.mark.parametrize(
    ("shown", "group"),
    [
        (dispute("MORE_PROOF"), Group.LOOK),
        (dispute("FIGHT", status="under_review"), Group.DONE),
        (dispute("MORE_PROOF", status="lost"), Group.DONE),
        (dispute(None, stop="deadline_passed"), Group.DONE),
        # It is still open, but the agent gave no answer to approve.
        (dispute("FIGHT"), Group.LOOK),
        (dispute(None, stop="model_error"), Group.LOOK),
        (dispute(looked=False), Group.NEW),
    ],
)
def test_where_a_dispute_goes(shown: DisputeView, group: Group) -> None:
    assert only(worklist([], [shown], [])).group == group


def test_what_nobody_looked_at_has_a_group_of_its_own() -> None:
    assert only(worklist([case(looked=False)], [], [])).group == Group.NEW


def test_a_decided_fix_waits_no_longer() -> None:
    """The recording never changes, so the visit remembers what was decided."""
    held = case(fixes=[fix("held")])

    item = only(worklist([held], [], [], decided={"p1": "approved"}))

    assert item.group == Group.DONE


def test_what_cannot_be_undone_comes_first() -> None:
    refund = waiting("p1", destination="pay_1", action="REFUND_ONE_PAYMENT")
    reply = waiting("p2", "disp_1", words="Dear bank", action="SUBMIT_REPLY")
    big = case(fixes=[fix("held", name="p3")]).model_copy(update={"id": "case_2"})
    items = worklist(
        [big, case(fixes=[fix("held")])],
        [dispute("FIGHT")],
        [waiting("p3", "case_2", amount_paise=10**9), refund, reply],
    )

    assert [(item.id, item.final) for item in items] == [
        ("disp_1", True),
        ("case_1", True),
        ("case_2", False),
    ]


def test_the_examples_fall_into_three_groups() -> None:
    store = DemoStore()

    items = worklist(store.cases(), store.disputes(), store.waiting())

    groups = [item.group for item in items]
    assert len(items) == 32
    assert {group: groups.count(group) for group in Group} == {
        Group.APPROVE: 11,
        Group.LOOK: 9,
        Group.DONE: 12,
        Group.NEW: 0,
    }
    # Nothing that waits may be missing from the list.
    waits = {view.about_id for view in store.waiting()}
    assert {item.id for item in items if item.group == Group.APPROVE} == waits
