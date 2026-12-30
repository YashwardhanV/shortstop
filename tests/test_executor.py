"""Sending refunds when the network, the user or the program misbehaves."""

import subprocess
import sys
import time
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
from threading import Barrier
from typing import NoReturn
from uuid import UUID

import pytest
from pydantic import SecretStr, ValidationError
from shop import NOON, RUPEES, Shop
from sqlalchemy import select, text
from sqlalchemy.orm import Session
from test_approvals import code, held, state

from shortstop.approvals import approve, reject
from shortstop.executor import NotReady, recover, run_once, send
from shortstop.fake_razorpay import (
    FAKE_KEY,
    FAKE_SECRET,
    Crash,
    FakeRazorpay,
    Fault,
    serve,
)
from shortstop.guard import Outcome, set_switch
from shortstop.models import AuditEvent, ProposalState, Refund
from shortstop.progress import State
from shortstop.razorpay import (
    ExecutorSettings,
    KeyRefusedError,
    Razorpay,
    UnclearError,
)

LATER = NOON + timedelta(minutes=3)


@pytest.fixture
def fake() -> FakeRazorpay:
    """Knows the shop's first ten payments, and can be told to misbehave."""
    return FakeRazorpay({f"pay_{n}": 5_000 * RUPEES for n in range(1, 11)})


@pytest.fixture
def razorpay(fake: FakeRazorpay) -> Razorpay:
    settings = ExecutorSettings(
        razorpay_key_id=FAKE_KEY, razorpay_key_secret=SecretStr(FAKE_SECRET)
    )
    return Razorpay(settings, transport=fake.transport())


def allowed(shop: Shop, amount: int = 400 * RUPEES) -> UUID:
    proposal_id = shop.propose(shop.sell(), amount)
    assert shop.ask(proposal_id).outcome == Outcome.ALLOW
    return proposal_id


def approved(shop: Shop, at: datetime = NOON) -> UUID:
    proposal_id = held(shop)
    approve(shop.engine, proposal_id, code(shop, proposal_id), by="asha", at=at)
    return proposal_id


# --- The normal way -----------------------------------------------------------------


@pytest.mark.parametrize("ready", [allowed, approved])
def test_an_allowed_or_approved_refund_goes_through(
    shop: Shop, fake: FakeRazorpay, razorpay: Razorpay, ready: Callable[[Shop], UUID]
) -> None:
    proposal_id = ready(shop)

    assert send(shop.engine, razorpay, proposal_id, NOON) == State.DONE

    (sent,) = fake.refunds
    with Session(shop.engine) as session:
        record = session.get_one(ProposalState, proposal_id)
        refund = session.scalars(select(Refund)).one()
    assert record.refund_id == refund.id == sent["id"]
    assert (refund.payment_id, refund.amount_paise) == (
        sent["payment_id"],
        sent["amount"],
    )
    assert sent["receipt"] == proposal_id.hex


def test_a_finished_refund_is_not_counted_twice_by_the_guard(
    shop: Shop, razorpay: Razorpay
) -> None:
    payment = shop.sell(500 * RUPEES)
    first = shop.propose(payment, 300 * RUPEES)
    shop.ask(first)
    send(shop.engine, razorpay, first, NOON)

    assert shop.refund(payment, 200 * RUPEES).outcome == Outcome.ALLOW
    assert shop.refund(payment, 1).outcome == Outcome.BLOCK


# --- What it refuses ----------------------------------------------------------------


def test_nothing_else_is_ever_sent(
    shop: Shop, fake: FakeRazorpay, razorpay: Razorpay
) -> None:
    not_checked = shop.propose(shop.sell(), 100)
    waiting = held(shop)
    turned_down = held(shop)
    reject(shop.engine, turned_down, by="asha", reason="no", at=NOON)
    blocked = shop.propose(shop.sell(100), 200)
    shop.ask(blocked)
    bookkeeping = shop.propose(shop.sell(), 100, "RECORD_FEE")
    shop.ask(bookkeeping)

    for proposal_id in (not_checked, waiting, turned_down, blocked, bookkeeping):
        with pytest.raises(NotReady):
            send(shop.engine, razorpay, proposal_id, NOON)
    run_once(shop.engine, razorpay, NOON)

    assert fake.requests == 0


@pytest.mark.parametrize("forged", ["allowed", "approved"])
def test_a_forged_state_is_not_enough(
    shop: Shop, fake: FakeRazorpay, razorpay: Razorpay, forged: str
) -> None:
    """The state alone is not trusted. The decision and approval must be there too."""
    proposal_id = held(shop)
    with shop.engine.begin() as connection:
        connection.execute(text(f"UPDATE proposal_state SET state = '{forged}'"))

    with pytest.raises(NotReady):
        send(shop.engine, razorpay, proposal_id, NOON)

    assert fake.requests == 0


def test_an_expired_approval_goes_back_to_waiting(
    shop: Shop, fake: FakeRazorpay, razorpay: Razorpay
) -> None:
    proposal_id = approved(shop)
    late = NOON + timedelta(minutes=30)

    with pytest.raises(NotReady, match="expired"):
        send(shop.engine, razorpay, proposal_id, late)

    assert (fake.requests, state(shop, proposal_id)) == (0, State.HELD)
    approve(shop.engine, proposal_id, code(shop, proposal_id), by="asha", at=late)
    assert send(shop.engine, razorpay, proposal_id, late) == State.DONE


def test_the_kill_switch_stops_a_refund_that_was_already_approved(
    shop: Shop, fake: FakeRazorpay, razorpay: Razorpay
) -> None:
    proposal_id = approved(shop)
    set_switch(shop.engine, stopped=True, reason="pause", by="tester")

    with pytest.raises(NotReady, match="kill switch"):
        send(shop.engine, razorpay, proposal_id, NOON)
    assert fake.requests == 0

    set_switch(shop.engine, stopped=False, reason="go on", by="tester")
    assert send(shop.engine, razorpay, proposal_id, NOON) == State.DONE


# --- Never twice --------------------------------------------------------------------


def test_a_double_click_sends_one_refund(
    shop: Shop, fake: FakeRazorpay, razorpay: Razorpay
) -> None:
    """Even if Razorpay's own protection against repeats were to fail."""
    fake.ignores_idempotency = True
    proposal_id = allowed(shop)
    together = Barrier(4)

    def click(_: int) -> str:
        together.wait()
        try:
            return send(shop.engine, razorpay, proposal_id, NOON)
        except NotReady:
            return "not ready"

    with ThreadPoolExecutor(4) as pool:
        results = sorted(pool.map(click, range(4)))

    assert results == ["done", "not ready", "not ready", "not ready"]
    assert len(fake.refunds) == 1


def test_a_crash_after_sending_never_causes_a_second_refund(
    shop: Shop, fake: FakeRazorpay, razorpay: Razorpay
) -> None:
    fake.ignores_idempotency = True
    fake.faults = [Fault.CRASH_AFTER]
    proposal_id = allowed(shop)

    with pytest.raises(Crash):
        send(shop.engine, razorpay, proposal_id, NOON)
    assert state(shop, proposal_id) == State.SENDING

    for minutes in range(1, 6):  # The program starts again, several times.
        run_once(shop.engine, razorpay, NOON + timedelta(minutes=minutes))

    assert state(shop, proposal_id) == State.DONE
    assert len(fake.refunds) == 1


def test_killing_the_real_program_never_causes_a_second_refund(
    shop: Shop,
    fake: FakeRazorpay,
    razorpay: Razorpay,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The refund is made, and the program is killed before it hears the answer."""
    fake.ignores_idempotency = True
    fake.reply_delay = 1
    proposal_id = allowed(shop)
    url = shop.engine.url.render_as_string(hide_password=False)
    monkeypatch.setenv("DATABASE_URL", url)
    monkeypatch.setenv("RAZORPAY_KEY_ID", FAKE_KEY)
    monkeypatch.setenv("RAZORPAY_KEY_SECRET", FAKE_SECRET)
    monkeypatch.setenv("NO_PROXY", "127.0.0.1")

    with serve(fake, port=0) as port:
        monkeypatch.setenv("RAZORPAY_URL", f"http://127.0.0.1:{port}")
        program = subprocess.Popen(
            [sys.executable, "-c", "from shortstop.executor import main; main()"],
            stderr=subprocess.DEVNULL,
        )
        give_up = time.monotonic() + 20
        while not fake.refunds and time.monotonic() < give_up:
            time.sleep(0.01)
        program.kill()
        program.wait()

    assert (state(shop, proposal_id), len(fake.refunds)) == (State.SENDING, 1)
    for minutes in (1, 3, 5):
        run_once(shop.engine, razorpay, datetime.now(UTC) + timedelta(minutes=minutes))
    assert (state(shop, proposal_id), len(fake.refunds)) == (State.DONE, 1)


def test_a_crash_before_the_request_left_is_sent_again(
    shop: Shop, fake: FakeRazorpay, razorpay: Razorpay
) -> None:
    fake.faults = [Fault.CRASH_BEFORE]
    proposal_id = allowed(shop)
    with pytest.raises(Crash):
        send(shop.engine, razorpay, proposal_id, NOON)

    run_once(shop.engine, razorpay, LATER)

    assert state(shop, proposal_id) == State.DONE
    assert len(fake.refunds) == 1


@pytest.mark.parametrize("fault", [Fault.LOST_REPLY, Fault.ERROR_AFTER, Fault.NONSENSE])
def test_an_unclear_refund_is_looked_up_and_not_sent_again(
    shop: Shop, fake: FakeRazorpay, razorpay: Razorpay, fault: Fault
) -> None:
    fake.ignores_idempotency = True
    fake.faults = [fault]
    proposal_id = allowed(shop)

    assert send(shop.engine, razorpay, proposal_id, NOON) == State.UNCLEAR
    with pytest.raises(NotReady):
        send(shop.engine, razorpay, proposal_id, NOON)
    recover(shop.engine, razorpay, NOON)

    assert state(shop, proposal_id) == State.DONE
    assert len(fake.refunds) == 1


def test_a_request_that_never_arrived_waits_before_it_is_sent_again(
    shop: Shop, fake: FakeRazorpay, razorpay: Razorpay
) -> None:
    fake.faults = [Fault.NEVER_ARRIVED]
    proposal_id = allowed(shop)
    assert send(shop.engine, razorpay, proposal_id, NOON) == State.UNCLEAR

    run_once(shop.engine, razorpay, NOON + timedelta(seconds=119))
    assert (state(shop, proposal_id), len(fake.refunds)) == (State.UNCLEAR, 0)

    run_once(shop.engine, razorpay, NOON + timedelta(seconds=120))
    assert (state(shop, proposal_id), len(fake.refunds)) == (State.DONE, 1)


def test_a_retry_needs_a_fresh_approval_if_the_first_ran_out(
    shop: Shop, fake: FakeRazorpay, razorpay: Razorpay
) -> None:
    fake.faults = [Fault.NEVER_ARRIVED]
    proposal_id = approved(shop)
    send(shop.engine, razorpay, proposal_id, NOON)

    run_once(shop.engine, razorpay, NOON + timedelta(minutes=31))

    assert (state(shop, proposal_id), len(fake.refunds)) == (State.HELD, 0)


def test_a_refund_that_may_still_arrive_is_not_sent_again(
    shop: Shop, fake: FakeRazorpay, razorpay: Razorpay
) -> None:
    fake.faults = [Fault.CRASH_BEFORE]
    proposal_id = allowed(shop)
    with pytest.raises(Crash):
        send(shop.engine, razorpay, proposal_id, NOON)

    run_once(shop.engine, razorpay, NOON + timedelta(seconds=30))

    assert (state(shop, proposal_id), fake.refunds) == (State.SENDING, [])


def test_a_late_unclear_answer_does_not_undo_a_confirmed_refund(
    shop: Shop, fake: FakeRazorpay, razorpay: Razorpay
) -> None:
    class SlowToHear(Razorpay):
        def refund(self, payment_id: str, amount_paise: int, receipt: str) -> NoReturn:
            super().refund(payment_id, amount_paise, receipt)
            recover(shop.engine, razorpay, NOON)  # Another copy finds it first.
            raise UnclearError("timed out")

    settings = ExecutorSettings(
        razorpay_key_id=FAKE_KEY, razorpay_key_secret=SecretStr(FAKE_SECRET)
    )
    proposal_id = allowed(shop)

    result = send(
        shop.engine,
        SlowToHear(settings, transport=fake.transport()),
        proposal_id,
        NOON,
    )

    assert result == state(shop, proposal_id) == State.DONE


def test_it_gives_up_after_three_tries_and_leaves_it_for_a_person(
    shop: Shop, fake: FakeRazorpay, razorpay: Razorpay
) -> None:
    fake.faults = [Fault.NEVER_ARRIVED] * 9
    proposal_id = allowed(shop)

    for minutes in range(0, 60, 5):
        run_once(shop.engine, razorpay, NOON + timedelta(minutes=minutes))

    assert state(shop, proposal_id) == State.UNCLEAR
    assert len(fake.faults) == 6


def test_a_lookup_that_fails_changes_nothing(
    shop: Shop, fake: FakeRazorpay, razorpay: Razorpay
) -> None:
    fake.faults = [Fault.LOST_REPLY]
    proposal_id = allowed(shop)
    send(shop.engine, razorpay, proposal_id, NOON)
    fake.lookups_fail = True

    run_once(shop.engine, razorpay, LATER)

    assert state(shop, proposal_id) == State.UNCLEAR
    assert len(fake.refunds) == 1


# --- When Razorpay says no ----------------------------------------------------------


def test_a_refused_refund_fails_and_gives_back_the_limits(
    shop: Shop, fake: FakeRazorpay, razorpay: Razorpay
) -> None:
    fake.payments["pay_1"] = 1  # Razorpay thinks less was paid than we do.
    proposal_id = allowed(shop)

    assert send(shop.engine, razorpay, proposal_id, NOON) == State.FAILED

    limit = {"daily_limit_paise": 400 * RUPEES}
    assert shop.refund(shop.sell(), 400 * RUPEES, **limit).outcome == Outcome.ALLOW


def test_a_refusal_on_a_second_try_is_unclear_and_not_failed(
    shop: Shop, fake: FakeRazorpay, razorpay: Razorpay
) -> None:
    """The first try may still be on its way, so its share of the limits is kept."""
    fake.faults = [Fault.NEVER_ARRIVED, Fault.REFUSED]
    proposal_id = allowed(shop)
    send(shop.engine, razorpay, proposal_id, NOON)

    run_once(shop.engine, razorpay, LATER)

    assert state(shop, proposal_id) == State.UNCLEAR


def test_a_wrong_key_stops_the_program_and_sends_nothing(
    shop: Shop, fake: FakeRazorpay
) -> None:
    wrong = ExecutorSettings(
        razorpay_key_id=FAKE_KEY, razorpay_key_secret=SecretStr("wrong")
    )
    proposal_id = allowed(shop)

    with pytest.raises(KeyRefusedError):
        send(
            shop.engine, Razorpay(wrong, transport=fake.transport()), proposal_id, NOON
        )

    assert (state(shop, proposal_id), fake.refunds) == (State.ALLOWED, [])


# --- The key ------------------------------------------------------------------------


@pytest.mark.parametrize("key", ["rzp_live_abc", "", "RZP_TEST_abc", " rzp_test_abc"])
def test_only_a_test_key_is_accepted(key: str) -> None:
    with pytest.raises(ValidationError, match="rzp_test_"):
        ExecutorSettings(razorpay_key_id=key, razorpay_key_secret=SecretStr("s"))


@pytest.mark.parametrize("key", [{"razorpay_key_id": "rzp_live_SECRETID"}, {}])
def test_a_mistake_in_the_settings_never_shows_the_key(
    key: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("RAZORPAY_KEY_SECRET", "TOPSECRET")

    with pytest.raises(ValidationError) as caught:
        ExecutorSettings(**key)  # type: ignore[arg-type]

    assert "SECRET" not in str(caught.value).replace("razorpay_key_secret", "")


def test_the_agent_never_loads_the_code_that_holds_the_key() -> None:
    program = (
        "import sys, shortstop.investigations, shortstop.score_run, "
        "shortstop.guard_cli, shortstop.approvals;"
        "print({'shortstop.razorpay', 'shortstop.executor'} & set(sys.modules))"
    )

    found = subprocess.run([sys.executable, "-c", program], capture_output=True)

    assert found.stdout.decode().strip() == "set()", found.stderr


def test_every_step_of_a_refund_is_recorded(
    shop: Shop, fake: FakeRazorpay, razorpay: Razorpay
) -> None:
    fake.faults = [Fault.LOST_REPLY]
    proposal_id = approved(shop)
    send(shop.engine, razorpay, proposal_id, NOON)
    recover(shop.engine, razorpay, NOON)

    with Session(shop.engine) as session:
        events = session.scalars(select(AuditEvent).order_by(AuditEvent.id)).all()
    assert [event.state for event in events] == [
        "proposed",
        "held",
        "approved",
        "sending",
        "unclear",
        "done",
    ]
