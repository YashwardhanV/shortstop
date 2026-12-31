"""Puts the invented disputes, their records and hidden answers in the database."""

import argparse
import sys
from collections.abc import Sequence

from sqlalchemy import create_engine, insert, select
from sqlalchemy.orm import Session

from oppslab.models import DisputeAnswer
from oppslab.records import as_row
from oppslab.testdata.generator import DisputeData, generate
from shortstop.config import Settings
from shortstop.models import Base
from shortstop.testdata.load import column_values


def load(session: Session, data: DisputeData) -> None:
    """Save everything or nothing. The caller commits."""
    tables: list[Sequence[Base]] = [
        data.disputes,
        [as_row(record) for record in data.records],
        data.answers,
    ]
    for rows in tables:
        if rows:
            session.execute(insert(type(rows[0])), [column_values(row) for row in rows])


def main() -> None:
    argparse.ArgumentParser(description="Load the 100 test disputes.").parse_args()
    engine = create_engine(Settings().database_url)
    with Session(engine) as session, session.begin():
        if session.scalar(select(DisputeAnswer.dispute_id).limit(1)) is not None:
            sys.exit("Nothing loaded: this database already holds the test disputes.")
        load(session, generate())
    print("Loaded 100 disputes: 30 for practice, 70 locked.")
