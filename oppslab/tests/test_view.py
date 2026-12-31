"""What the model is shown of a case."""

import json
from datetime import datetime

import pytest
from sqlalchemy.orm import Session
from worlds import RAISED_AT, play

from oppslab.casefile import CaseFile
from oppslab.draft import unproved_figures
from oppslab.prepare import Prepared, prepare
from oppslab.rulebook import Reason
from oppslab.testdata.recipes import statement_disagrees
from oppslab.view import show_case


@pytest.fixture
def file(session: Session) -> CaseFile:
    return play(session, statement_disagrees, Reason.REFUND_NOT_PROCESSED)


def shown(file: CaseFile, now: datetime = RAISED_AT) -> dict[str, list[dict[str, str]]]:
    prepared = prepare(file, now)
    assert isinstance(prepared, Prepared)
    found: dict[str, list[dict[str, str]]] = json.loads(show_case(file, prepared))
    return found


def test_every_record_is_shown_once_with_its_id(file: CaseFile) -> None:
    view = shown(file)

    ids = [row["id"] for rows in view["records"].values() for row in rows]  # type: ignore[attr-defined]

    assert sorted(ids) == sorted(file.records)


def test_the_id_comes_first(file: CaseFile) -> None:
    for rows in shown(file)["records"].values():  # type: ignore[attr-defined]
        assert all(next(iter(row)) == "id" for row in rows)


def test_figures_copied_from_the_view_pass_the_draft_check(file: CaseFile) -> None:
    """Otherwise the model would be marked down for copying what it was shown."""
    view = shown(file)
    checked = 0

    for rows in view["records"].values():  # type: ignore[attr-defined]
        for row in rows:
            for key in ("amount", "created_at", "placed_at", "issued_at", "posted_on"):
                if key in row:
                    figure = row[key].split(",")[0] if key != "amount" else row[key]
                    assert unproved_figures(figure, [file.records[row["id"]]]) == []
                    checked += 1

    assert checked > 20


def test_amounts_are_shown_in_rupees_and_never_in_paise(file: CaseFile) -> None:
    text = json.dumps(shown(file), ensure_ascii=False)

    assert "paise" not in text
    assert f"₹{file.payment.amount_paise // 100:,}." in text


def test_the_rule_and_what_is_missing_are_shown(file: CaseFile) -> None:
    dispute = shown(file)["dispute"]

    assert dispute["claim"] == "REFUND_NOT_PROCESSED"  # type: ignore[call-overload]
    assert "BANK_STATEMENT" in dispute["proof_not_found"]  # type: ignore[call-overload]
