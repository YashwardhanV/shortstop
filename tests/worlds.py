"""Puts a hand-built world into the database, to be rolled back after the test."""

from sqlalchemy.orm import Session

from shortstop.models import MismatchCase
from shortstop.testdata.generator import World
from shortstop.tools import Toolbox


def toolbox_for(session: Session, world: World, case: MismatchCase) -> Toolbox:
    session.add_all(world.payments)
    session.flush()
    session.add_all([*world.refunds, *world.lines, *world.entries, case])
    session.flush()
    return Toolbox(session.connection())
