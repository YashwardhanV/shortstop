"""Puts the generated cases and their answer key into the database."""

import sys
from collections import Counter
from collections.abc import Sequence

from sqlalchemy import create_engine, insert, inspect, select
from sqlalchemy.orm import Session

from shortstop.config import Settings
from shortstop.models import AnswerKey, Base
from shortstop.testdata.generator import SEED, Dataset, generate


class AlreadyLoadedError(Exception):
    pass


def load(session: Session, data: Dataset) -> None:
    """Save everything or nothing. The caller commits."""
    if session.scalar(select(AnswerKey.case_id).limit(1)) is not None:
        raise AlreadyLoadedError("this database already holds a set of test cases")
    # Parents before children, so the foreign keys are satisfied.
    tables: list[Sequence[Base]] = [
        data.payments,
        data.refunds,
        data.settlement_lines,
        data.ledger_entries,
        data.cases,
        data.answers,
        data.components,
    ]
    for rows in tables:
        session.execute(insert(type(rows[0])), [column_values(row) for row in rows])


def column_values(row: Base) -> dict[str, object]:
    columns = inspect(type(row)).columns
    return {
        column.key: getattr(row, column.key)
        for column in columns
        if column.computed is None and column.key is not None
    }


def main() -> None:
    data = generate(SEED)
    engine = create_engine(Settings().database_url)
    try:
        with Session(engine) as session, session.begin():
            load(session, data)
    except AlreadyLoadedError as error:
        sys.exit(f"Nothing loaded: {error}.")
    splits = Counter(answer.split for answer in data.answers)
    print(
        f"Loaded {len(data.cases)} cases from seed {SEED}: "
        f"{splits['practice']} for practice, {splits['locked']} locked."
    )
