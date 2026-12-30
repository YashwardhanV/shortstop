"""Puts the invented disputes and their answers into the database."""

import sys
from collections import Counter
from collections.abc import Sequence

from sqlalchemy import create_engine, insert, inspect, select
from sqlalchemy.orm import Session

from oppslab.config import Settings
from oppslab.models import Base, DisputeAnswer
from oppslab.testdata.generator import SEED, Dataset, generate


class AlreadyLoadedError(Exception):
    pass


def load(session: Session, data: Dataset) -> None:
    """Save everything or nothing. The caller commits."""
    if session.scalar(select(DisputeAnswer.dispute_id).limit(1)) is not None:
        raise AlreadyLoadedError("this database already holds a set of test cases")
    # Parents before children, so the foreign keys are satisfied.
    tables: list[Sequence[Base]] = [
        data.customers,
        data.orders,
        data.payments,
        data.authorisations,
        data.invoices,
        data.refunds,
        data.statement_lines,
        data.shipments,
        data.courier_events,
        data.chat_messages,
        data.store_policies,
        data.disputes,
        data.answers,
    ]
    for rows in tables:
        session.execute(insert(type(rows[0])), [column_values(row) for row in rows])


def column_values(row: Base) -> dict[str, object]:
    columns = inspect(type(row)).columns
    return {
        column.key: getattr(row, column.key)
        for column in columns
        if column.key is not None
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
        f"Loaded {len(data.disputes)} disputes from seed {SEED}: "
        f"{splits['practice']} for practice, {splits['locked']} locked."
    )
