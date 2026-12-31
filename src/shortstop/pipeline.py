"""Takes a case all the way: plain rules, then the agent, then the guard.

It stops there. A person approves what the guard holds, and only the executor sends
anything.
"""

import argparse
import sys
from dataclasses import dataclass

from sqlalchemy import Engine, create_engine, exists, select
from sqlalchemy.orm import Session

from shortstop.answers import refuse_locked
from shortstop.config import Settings
from shortstop.guard import decide
from shortstop.investigations import save
from shortstop.investigator import Investigation, Model, OutOfQuotaError, investigate
from shortstop.models import AnswerKey, InvestigationRecord, MismatchCase
from shortstop.modes import HOW, add_mode, chosen_model
from shortstop.proposals import propose
from shortstop.rules import explain
from shortstop.tools import Toolbox, open_toolbox

RULES = "plain rules, no model"


@dataclass(frozen=True)
class Ended:
    case_id: str
    solved_by: str
    causes: list[str]
    # What the guard said about each proposed action.
    outcomes: list[str]


def handle(
    engine: Engine, tools: Toolbox, model: Model | None, case_id: str
) -> Ended | None:
    """Returns None when the case needs a model and there isn't one."""
    with Session(engine) as session:
        refuse_locked(session, case_id)
    run = by_rules(tools, case_id)
    if run is None:
        if model is None:
            return None
        run = investigate(case_id, model, tools)
    with Session(engine) as session, session.begin():
        proposal_ids = propose(session, save(session, run))
    return Ended(
        case_id=case_id,
        solved_by=run.model,
        causes=sorted(run.causes),
        outcomes=[
            str(decide(engine, proposal_id).outcome) for proposal_id in proposal_ids
        ],
    )


def by_rules(tools: Toolbox, case_id: str) -> Investigation | None:
    """An answer from the rules, in the same form as one from the agent."""
    parts = explain(tools, case_id)
    if parts is None:
        return None
    return Investigation(
        case_id=case_id,
        model=RULES,
        stop_reason="answered",
        detail=None,
        findings=parts,
        explanation=None,
        confidence=None,
        tool_calls=0,
        input_tokens=0,
        output_tokens=0,
        cost_microusd=0,
        duration_ms=0,
        prompt_version="none",
    )


def new_cases(engine: Engine) -> list[str]:
    """Cases that nobody has looked at, without the locked ones."""
    with Session(engine) as session:
        return list(
            session.scalars(
                select(MismatchCase.id)
                .where(
                    ~exists().where(InvestigationRecord.case_id == MismatchCase.id),
                    ~exists()
                    .where(AnswerKey.case_id == MismatchCase.id)
                    .where(AnswerKey.split == "locked"),
                )
                .order_by(MismatchCase.id)
            )
        )


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Explain cases and put the fixes to the guard. Without case IDs, "
        "it takes every new one."
    )
    parser.add_argument("case_ids", nargs="*")
    add_mode(parser)
    options = parser.parse_args()
    settings = Settings()
    model = chosen_model(settings, options.claude_code)
    engine = create_engine(settings.database_url)
    left = 0
    try:
        with open_toolbox(settings) as tools:
            for case_id in options.case_ids or new_cases(engine):
                ended = handle(engine, tools, model, case_id)
                if ended is None:
                    left += 1
                    continue
                print(
                    f"{case_id}: {', '.join(ended.causes)} ({ended.solved_by}) "
                    f"-> {', '.join(ended.outcomes)}",
                    flush=True,
                )
    except OutOfQuotaError as error:
        sys.exit(f"{error} The cases that are left will be taken next time.")
    finally:
        engine.dispose()
    if left:
        need = "case needs" if left == 1 else "cases need"
        print(f"{left} {need} the agent. To run it, {HOW}.")
