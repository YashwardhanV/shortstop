"""Every visitor has a database of their own, and the AI has a limit."""

import os
from collections.abc import Iterator
from datetime import date
from pathlib import Path

import pytest
from langchain_core.exceptions import ModelAPIError
from scripted import Move, ScriptedModel, answer, call, move
from sqlalchemy import create_engine, make_url, text

from shortstop.app.try_it import BOOKS, REPORT, SAMPLES, VisitStore
from shortstop.config import Settings
from shortstop.investigator import OutOfQuotaError
from shortstop.uploads import Upload, match, read_books, read_report
from shortstop.visits import (
    AI_CASES_AN_UPLOAD,
    LASTS_SECONDS,
    OUT_FOR_TODAY,
    Allowance,
    Visit,
    Visits,
    explain_all,
    own_server,
)

NAME = f"testvisit_{os.environ.get('PYTEST_XDIST_WORKER', 'main')}"


class Clock:
    time = 0.0

    def __call__(self) -> float:
        return self.time


@pytest.fixture
def clock() -> Clock:
    return Clock()


@pytest.fixture
def visits(clock: Clock) -> Iterator[Visits]:
    visits = Visits(make_url(Settings().database_url), NAME, clock, most_open=2)
    yield visits
    visits.close()


def sample() -> Upload:
    report = read_report((SAMPLES / REPORT).read_bytes())
    books = read_books((SAMPLES / BOOKS).read_bytes())
    return match(report, books, report.settlements[0][0])


def run(visit: Visit, model: ScriptedModel | None, allowance: Allowance) -> None:
    for _ in explain_all(visit, model, allowance):
        pass


def dont_know(times: int) -> list[Move]:
    return [answer() for _ in range(times)]


def test_the_rules_take_what_they_can_without_a_model(visits: Visits) -> None:
    visit = visits.start(sample())

    run(visit, None, Allowance())

    causes = [cause for ended in visit.ended.values() for cause in ended.causes]
    assert sorted(causes) == ["FEE_DEDUCTED", "REFUND_NETTED", "SETTLED_LATER"]
    assert len(visit.left) == 4
    assert visit.stopped is not None and "switched on" in visit.stopped


def test_the_sample_holds_a_double_charge_that_a_person_can_approve(
    visits: Visits,
) -> None:
    upload = sample()
    orders = [payment.order_id for payment in upload.payments]
    first, second = (p for p in upload.payments if orders.count(p.order_id) == 2)
    case = next(
        case for case in upload.cases if case.transaction_id in (first.id, second.id)
    )
    upload.cases[:] = [case]
    visit = visits.start(upload)
    model = ScriptedModel(
        move(
            call("get_payment", payment_or_order_id=first.order_id),
            call("get_settlement_lines", payment_or_settlement_id=case.transaction_id),
        ),
        answer(("PAID_TWICE", [first.id, second.id])),
    )

    run(visit, model, Allowance())

    store = VisitStore(visit.engine)
    (waiting,) = store.waiting()
    assert waiting.action == "REFUND_ONE_PAYMENT"
    assert waiting.amount_paise == first.amount_paise
    assert "Nothing is sent" in store.approve(waiting)
    (after,) = store.cases()
    assert [fix.state for fix in after.fixes] == ["approved"]
    assert store.waiting() == []


def test_visitors_cannot_see_each_other(visits: Visits) -> None:
    mine, theirs = visits.start(sample()), visits.start(sample())

    run(mine, None, Allowance())

    assert any(case.causes for case in VisitStore(mine.engine).cases())
    assert not any(case.causes for case in VisitStore(theirs.engine).cases())


def test_the_agent_can_only_read_a_visitor_s_database(visits: Visits) -> None:
    visit = visits.start(sample())
    agent = create_engine(visit.settings.agent_database_url)

    with agent.connect() as connection, pytest.raises(Exception, match="read-only"):
        connection.execute(text("DELETE FROM payment"))
    agent.dispose()


def test_a_visit_ends_after_an_hour(visits: Visits, clock: Clock) -> None:
    visit = visits.start(sample())
    clock.time = LASTS_SECONDS
    assert visits.is_open(visit)

    clock.time += LASTS_SECONDS + 1

    assert not visits.is_open(visit)
    assert databases(visits) == [visits.empty]


def test_the_oldest_visit_makes_room(visits: Visits, clock: Clock) -> None:
    first = visits.start(sample())
    clock.time = 1
    second = visits.start(sample())
    clock.time = 2

    third = visits.start(sample())

    assert [visits.is_open(v) for v in (first, second, third)] == [False, True, True]


def test_ending_a_visit_deletes_its_files(visits: Visits) -> None:
    visit = visits.start(sample())

    visits.end(visit)

    assert databases(visits) == [visits.empty]


def databases(visits: Visits) -> list[str]:
    with visits.admin.connect() as connection:
        return list(
            connection.scalars(
                text("SELECT datname FROM pg_database WHERE starts_with(datname, :n)"),
                {"n": f"{visits.name}_"},
            )
        )


# --- The limits -----------------------------------------------------------------------


def test_the_ai_stops_at_the_limit_for_everybody(visits: Visits) -> None:
    visit = visits.start(sample())
    allowance = Allowance(a_day=1)

    run(visit, ScriptedModel(*dont_know(1)), allowance)

    assert (visit.ai_cases, len(visit.left)) == (1, 3)
    assert visit.stopped == OUT_FOR_TODAY


def test_the_ai_stops_at_the_limit_for_one_upload(visits: Visits) -> None:
    visit = visits.start(sample())
    visit.ai_cases = AI_CASES_AN_UPLOAD
    allowance = Allowance()

    run(visit, ScriptedModel(), allowance)

    assert len(visit.left) == 4
    assert allowance.used == 0


def test_the_ai_stops_at_the_limit_for_one_visitor(visits: Visits) -> None:
    visit = visits.start(sample())

    for _ in explain_all(visit, ScriptedModel(*dont_know(2)), Allowance(), 2):
        pass

    assert (visit.ai_cases, len(visit.left)) == (2, 2)


def test_a_new_day_starts_a_new_allowance() -> None:
    days = [date(2026, 12, 31)]
    allowance = Allowance(a_day=1, today=lambda: days[-1])

    assert [allowance.take(), allowance.take()] == [True, False]
    days.append(date(2027, 1, 1))
    assert [allowance.take(), allowance.take()] == [True, False]


def test_nobody_asks_again_when_the_key_is_used_up(visits: Visits) -> None:
    visit, allowance = visits.start(sample()), Allowance()

    run(visit, ScriptedModel(OutOfQuotaError("used up")), allowance)

    assert visit.stopped == OUT_FOR_TODAY
    assert not allowance.take()


def test_an_error_never_shows_or_logs_the_key(
    visits: Visits, caplog: pytest.LogCaptureFixture
) -> None:
    visit = visits.start(sample())

    run(visit, ScriptedModel(RuntimeError("bad key secret-key-1")), Allowance())

    assert visit.stopped == "The AI can't be reached right now."
    assert "RuntimeError" in caplog.text
    assert "secret-key-1" not in caplog.text


def test_going_on_after_a_stop_does_only_the_rest(visits: Visits) -> None:
    visit = visits.start(sample())
    run(visit, ScriptedModel(answer(), RuntimeError("down")), Allowance())
    assert len(visit.left) == 3

    run(visit, ScriptedModel(*dont_know(3)), Allowance())

    assert (visit.left, visit.stopped) == ([], None)


def test_a_busy_service_leaves_the_cause_unknown(visits: Visits) -> None:
    visit = visits.start(sample())

    run(visit, ScriptedModel(ModelAPIError("busy"), *dont_know(3)), Allowance())

    runs = [r for c in visit.upload.cases for r in VisitStore(visit.engine).runs(c.id)]
    assert [r.stop_reason for r in runs].count("model_error") == 1


# --- The small Postgres that the demo brings along ------------------------------------


@pytest.mark.filterwarnings("ignore::Warning")
def test_the_app_can_bring_its_own_postgres() -> None:
    if os.name != "posix" or not Path("/tmp").is_dir():
        pytest.skip("made for the server that the demo runs on")
    visits = Visits(own_server())
    visit = visits.start(sample())

    run(visit, None, Allowance())

    assert len(visit.ended) == 3
    assert visits.near.host in (None, "")
    pairs = [("kitten", "sitting", 3), ("abc", "", 3), ("pay_1l", "pay_l1", 2)]
    with visit.engine.connect() as connection:
        for a, b, edits in pairs:
            query = text("SELECT levenshtein(CAST(:a AS text), CAST(:b AS text))")
            assert connection.scalar(query, {"a": a, "b": b}) == edits
    visits.close()
