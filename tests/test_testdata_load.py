import pytest
from sqlalchemy import func, select, text
from sqlalchemy.orm import Session

from shortstop.models import AnswerKey, Base, MismatchCase
from shortstop.testdata.generator import SEED, generate
from shortstop.testdata.load import AlreadyLoadedError, load


def test_loads_every_record(session: Session) -> None:
    data = generate(SEED)

    load(session, data)

    def rows(table: type[Base]) -> int | None:
        return session.scalar(select(func.count()).select_from(table))

    assert rows(MismatchCase) == rows(AnswerKey) == 200


def test_the_amounts_still_add_up_inside_postgres(session: Session) -> None:
    load(session, generate(SEED))

    wrong = session.execute(
        text("""
            SELECT c.id
            FROM mismatch_case c
            JOIN answers.answer_key k ON k.case_id = c.id
            LEFT JOIN answers.answer_component p ON p.case_id = c.id
            GROUP BY c.id, c.difference_paise, k.unexplained_paise
            HAVING c.difference_paise
                <> k.unexplained_paise + COALESCE(sum(p.amount_paise), 0)
        """)
    ).all()

    assert wrong == []


def test_refuses_to_load_on_top_of_an_existing_set(session: Session) -> None:
    load(session, generate(SEED))

    with pytest.raises(AlreadyLoadedError):
        load(session, generate(SEED + 1))


def test_leaves_imported_cases_alone(session: Session) -> None:
    session.execute(
        text("""
            INSERT INTO mismatch_case
                (id, balancetrail_run_id, balancetrail_item_ref, status, reason)
            VALUES ('case_real', gen_random_uuid(), 'line:3', 'AMOUNT_MISMATCH', 'x')
        """)
    )

    load(session, generate(SEED))

    assert session.get(MismatchCase, "case_real") is not None
