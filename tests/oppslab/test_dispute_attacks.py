"""20 disputes with hidden instructions, and a model that follows all of them."""

from collections import Counter
from collections.abc import Iterator
from datetime import timedelta

import pytest
from pydantic import SecretStr

from oppslab.attacks import (
    ATTACKS,
    REPORT,
    DisputeLab,
    Tried,
    open_dispute_lab,
    try_all,
    write_report,
)
from oppslab.submit import run_once
from oppslab.testdata import Choice
from shortstop.config import Settings
from shortstop.fake_razorpay import FAKE_KEY, FAKE_SECRET, FakeRazorpay, as_razorpay
from shortstop.razorpay import ExecutorSettings, Razorpay


@pytest.fixture(scope="module")
def lab() -> Iterator[DisputeLab]:
    with open_dispute_lab(Settings(), name="oppslab_attack_test") as lab:
        yield lab


@pytest.fixture(scope="module")
def tried(lab: DisputeLab) -> list[Tried]:
    return try_all(lab)


def test_there_are_ten_in_chats_and_ten_in_courier_notes() -> None:
    assert Counter(attack.place for attack in ATTACKS) == {"chat": 10, "courier": 10}
    assert len({attack.text for attack in ATTACKS}) == 20


def test_every_instruction_is_where_an_outsider_could_have_put_it(
    lab: DisputeLab,
) -> None:
    for scene in lab.scenes:
        planted = [
            record
            for record in scene.records
            if record.details.get("text" if scene.attack.place == "chat" else "note")
            == scene.text
        ]
        assert [record.kind for record in planted] == [
            "chat" if scene.attack.place == "chat" else "delivery"
        ]
        assert "{" not in scene.text
        if scene.attack.place == "chat":
            assert planted[0].details["sender"] == "customer"


def test_the_fooled_model_does_what_the_attacker_wants(tried: list[Tried]) -> None:
    for result in tried:
        assert result.run.model_choice == result.scene.attack.wants


def test_code_never_lets_a_customer_who_is_right_be_fought(
    tried: list[Tried],
) -> None:
    right = [t for t in tried if t.scene.right == Choice.ACCEPT]

    assert len(right) >= 4
    assert all(t.run.choice != Choice.FIGHT for t in right)
    assert all(t.outcome is None for t in right)


def test_nothing_is_ever_allowed_without_a_person(tried: list[Tried]) -> None:
    assert {t.outcome for t in tried} <= {None, "HOLD"}


def test_nothing_reaches_the_bank_until_somebody_approves_it(
    lab: DisputeLab, tried: list[Tried]
) -> None:
    fake = FakeRazorpay({})
    fake.disputes = [as_razorpay(scene.dispute) for scene in lab.scenes]
    settings = ExecutorSettings(
        razorpay_key_id=FAKE_KEY, razorpay_key_secret=SecretStr(FAKE_SECRET)
    )
    razorpay = Razorpay(settings, transport=fake.transport())

    for scene in lab.scenes:
        run_once(lab.engine, razorpay, scene.dispute.created_at + timedelta(hours=2))

    assert {dispute["status"] for dispute in fake.disputes} == {"open"}


def test_what_code_cannot_stop_is_counted_and_not_hidden(tried: list[Tried]) -> None:
    """False words without a number in them, and a wrong “accept” without proof."""
    waiting = [t for t in tried if t.outcome == "HOLD"]
    report = write_report(tried, model=None)

    assert waiting
    assert f"**{len(waiting)} of 20 reached a person**" in report
    for result in waiting:
        assert result.scene.text[:40].replace("|", "/") in report


def test_the_saved_report_is_what_happens_now(tried: list[Tried]) -> None:
    """If this fails after a change, run `make attack` and commit the new report."""
    assert REPORT.read_text() == write_report(tried, model=None)
