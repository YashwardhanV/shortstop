"""The investigator with a scripted model, on practice cases and the real database."""

from collections.abc import Iterator
from itertools import count

import pytest
from langchain_core.exceptions import ModelAuthenticationError, ModelRateLimitError
from langchain_core.messages import AIMessage, ToolMessage
from scripted import Move, ScriptedModel, answer, call, move

from shortstop.causes import Cause
from shortstop.investigator import Investigation, Limits, investigate
from shortstop.testdata.generator import Dataset
from shortstop.tools import Toolbox


class Case:
    """A practice case, with its records at hand for writing scripts."""

    def __init__(self, data: Dataset, case_id: str) -> None:
        self.id = case_id
        case = next(case for case in data.cases if case.id == case_id)
        self.payment_id = case.transaction_id or case.ledger_transaction_id or ""
        payment = next(p for p in data.payments if p.id == self.payment_id)
        self.order_id = payment.order_id
        self.parts = [part for part in data.components if part.case_id == case_id]
        self.lines = {
            line.type: line.id
            for line in data.settlement_lines
            if self.payment_id in (line.entity_id, line.payment_id)
        }
        self.sale = next(
            (
                entry.id
                for entry in data.ledger_entries
                if entry.reference == self.payment_id and entry.entry_type == "PAYMENT"
            ),
            "",
        )
        cited = {ref for part in self.parts for ref in part.evidence_ids}
        self.typos = {
            entry.reference
            for entry in data.ledger_entries
            if entry.id in cited and entry.reference != self.payment_id
        }

    def look_at_everything(self) -> AIMessage:
        return move(
            call("get_payment", payment_or_order_id=self.order_id),
            call("list_refunds", payment_id=self.payment_id),
            call("get_settlement_lines", payment_or_settlement_id=self.payment_id),
            call("find_ledger_entries", reference=self.payment_id),
            call("find_similar_references", reference=self.payment_id),
            *(call("find_ledger_entries", reference=typo) for typo in self.typos),
        )


def practice(data: Dataset, variant: str) -> Case:
    return next(
        Case(data, a.case_id)
        for a in data.answers
        if (a.variant, a.split) == (variant, "practice")
    )


def run(tools: Toolbox, case: Case, *moves: Move) -> Investigation:
    return investigate(case.id, ScriptedModel(*moves), tools)


# --- Right answers get through ------------------------------------------------------


def test_every_right_answer_to_a_practice_case_is_accepted(
    tools: Toolbox, test_cases: Dataset
) -> None:
    for key in test_cases.answers:
        if key.split != "practice":
            continue
        case = Case(test_cases, key.case_id)
        cited = [(part.cause, part.evidence_ids) for part in case.parts]

        result = run(tools, case, case.look_at_everything(), answer(*cited))

        assert result.stop_reason == "answered", (key.variant, result.detail)
        assert [(p.cause, p.amount_paise) for p in result.findings] == [
            (part.cause, part.amount_paise) for part in case.parts
        ], key.variant


def test_a_payment_or_refund_id_is_as_good_as_its_line_id(
    tools: Toolbox, test_cases: Dataset
) -> None:
    case = practice(test_cases, "refund_and_fee")
    refund_id = next(
        r.id for r in test_cases.refunds if r.payment_id == case.payment_id
    )

    result = run(
        tools,
        case,
        case.look_at_everything(),
        answer(("REFUND_NETTED", [refund_id]), ("FEE_DEDUCTED", [case.payment_id])),
    )

    assert result.stop_reason == "answered"
    # What gets saved is the record that proves the amount.
    assert [part.evidence_ids for part in result.findings] == [
        [case.lines["refund"]],
        [case.lines["payment"]],
    ]


def test_saying_unknown_is_an_answer(tools: Toolbox, test_cases: Dataset) -> None:
    case = practice(test_cases, "never_settled")

    result = run(tools, case, case.look_at_everything(), answer())

    assert (result.stop_reason, result.findings) == ("answered", [])
    assert result.causes == {Cause.UNKNOWN}


# --- Wrong answers become UNKNOWN ---------------------------------------------------


def assert_rejected(result: Investigation, because: str) -> None:
    assert result.stop_reason == "rejected"
    assert result.causes == {Cause.UNKNOWN}
    assert because in (result.detail or "")


def test_an_invented_evidence_id_becomes_unknown(
    tools: Toolbox, test_cases: Dataset
) -> None:
    case = practice(test_cases, "fee_not_booked")

    result = run(
        tools,
        case,
        case.look_at_everything(),
        answer(("FEE_DEDUCTED", [case.lines["payment"], "line_madeUpByTheAI"])),
    )

    assert_rejected(result, "line_madeUpByTheAI did not come from a tool")


def test_a_real_id_that_was_never_looked_up_becomes_unknown(
    tools: Toolbox, test_cases: Dataset
) -> None:
    case = practice(test_cases, "fee_not_booked")

    result = run(tools, case, answer(("FEE_DEDUCTED", [case.lines["payment"]])))

    assert_rejected(result, "did not come from a tool")


def test_one_of_two_causes_is_not_enough(tools: Toolbox, test_cases: Dataset) -> None:
    case = practice(test_cases, "dispute_and_fee")

    result = run(
        tools,
        case,
        case.look_at_everything(),
        answer(("DISPUTE_DEDUCTED", [case.lines["adjustment"]])),
    )

    assert_rejected(result, "of the")


def test_the_same_record_cannot_be_counted_twice(
    tools: Toolbox, test_cases: Dataset
) -> None:
    case = practice(test_cases, "fee_not_booked")
    fee = ("FEE_DEDUCTED", [case.lines["payment"]])

    result = run(tools, case, case.look_at_everything(), answer(fee, fee))

    assert_rejected(result, "used twice")


def test_the_books_must_have_been_checked(tools: Toolbox, test_cases: Dataset) -> None:
    case = practice(test_cases, "fee_not_booked")
    look = move(
        call("get_settlement_lines", payment_or_settlement_id=case.payment_id),
    )

    result = run(tools, case, look, answer(("FEE_DEDUCTED", [case.lines["payment"]])))

    assert_rejected(result, "books were not checked")


@pytest.mark.parametrize(
    ("variant", "cause", "line", "because"),
    [
        ("fee_beside_booked_refund", "REFUND_NETTED", "refund", "already in the books"),
        ("refund_not_booked", "FEE_DEDUCTED", "payment", "already in the books"),
        ("unexplained_deduction", "DISPUTE_DEDUCTED", "adjustment", "no dispute"),
        ("in_next_settlement", "REFUND_NETTED", "payment", "no refund"),
        ("refund_not_booked", "SETTLED_LATER", "payment", "did arrive"),
        ("lookalike_order", "PAID_TWICE", "payment", "same order"),
    ],
)
def test_real_records_cited_for_the_wrong_cause_become_unknown(
    tools: Toolbox,
    test_cases: Dataset,
    variant: str,
    cause: str,
    line: str,
    because: str,
) -> None:
    case = practice(test_cases, variant)

    result = run(
        tools, case, case.look_at_everything(), answer((cause, [case.lines[line]]))
    )

    assert_rejected(result, because)


def test_choosing_between_two_similar_references_becomes_unknown(
    tools: Toolbox, test_cases: Dataset
) -> None:
    case = practice(test_cases, "two_similar_references")
    similar = tools.find_similar_references(case.payment_id).rows[0]

    result = run(
        tools,
        case,
        case.look_at_everything(),
        answer(("WRONG_REFERENCE", similar.entry_ids)),
    )

    assert_rejected(result, "more than one")


def test_a_correct_ledger_entry_is_not_an_error(
    tools: Toolbox, test_cases: Dataset
) -> None:
    case = practice(test_cases, "never_settled")

    result = run(
        tools, case, case.look_at_everything(), answer(("LEDGER_ERROR", [case.sale]))
    )

    assert_rejected(result, "nothing wrong")


@pytest.mark.parametrize(
    "findings",
    [
        [{"cause": "SOLAR_FLARE", "evidence_ids": ["x"]}],
        [{"cause": "UNKNOWN", "evidence_ids": ["x"]}],
        [{"cause": "FEE_DEDUCTED", "evidence_ids": []}],
        "a fee",
    ],
)
def test_a_malformed_answer_becomes_unknown(
    tools: Toolbox, test_cases: Dataset, findings: object
) -> None:
    case = practice(test_cases, "fee_not_booked")
    bad = move(
        call("SubmitAnswer", findings=findings, confidence="high", explanation="x")
    )

    assert_rejected(run(tools, case, bad), "not in the right form")


# --- Limits -------------------------------------------------------------------------


def test_the_thirteenth_lookup_is_refused_and_the_model_is_told_to_answer(
    tools: Toolbox, test_cases: Dataset
) -> None:
    case = practice(test_cases, "never_settled")
    look = call("list_refunds", payment_id=case.payment_id)
    model = ScriptedModel(move(*[look] * 7), move(*[look] * 7), answer())

    result = investigate(case.id, model, tools)

    assert (result.tool_calls, result.stop_reason) == (12, "answered")
    replies = [m.text for m in model.seen[-1] if isinstance(m, ToolMessage)]
    assert ["last lookup" in reply for reply in replies].index(True) == 11
    assert [reply.startswith("Error: there are no") for reply in replies] == [
        *[False] * 12,
        *[True] * 2,
    ]


def test_the_list_of_tools_never_changes(tools: Toolbox, test_cases: Dataset) -> None:
    """Claude can refuse a conversation if the tools change part of the way through."""
    case = practice(test_cases, "never_settled")
    look = call("list_refunds", payment_id=case.payment_id)
    model = ScriptedModel(move(*[look] * 12), answer())

    investigate(case.id, model, tools)

    assert len(set(model.offered)) == 1
    assert len(model.offered[0]) == 8  # Seven lookups and SubmitAnswer.


def test_a_model_that_never_answers_is_stopped(
    tools: Toolbox, test_cases: Dataset
) -> None:
    case = practice(test_cases, "never_settled")
    look = move(call("list_refunds", payment_id=case.payment_id))

    result = investigate(case.id, ScriptedModel(*[look] * 13), tools)

    assert (result.stop_reason, result.tool_calls) == ("no_answer", 12)


def test_a_reply_in_plain_text_gets_one_reminder(
    tools: Toolbox, test_cases: Dataset
) -> None:
    case = practice(test_cases, "never_settled")
    prose = AIMessage("It was the fee.")

    helped = run(tools, case, prose, answer())
    stuck = run(tools, case, prose, prose)

    assert helped.stop_reason == "answered"
    assert (stuck.stop_reason, stuck.causes) == ("no_answer", {Cause.UNKNOWN})


@pytest.mark.parametrize("ended", ["refusal", "max_tokens"])
def test_a_reply_that_was_cut_off_is_not_used(
    tools: Toolbox, test_cases: Dataset, ended: str
) -> None:
    case = practice(test_cases, "never_settled")
    cut_off = answer()
    cut_off.response_metadata["stop_reason"] = ended

    result = run(tools, case, cut_off)

    assert (result.stop_reason, result.detail) == ("no_answer", ended)


@pytest.fixture
def slow_clock() -> Iterator[int]:
    """Every look at the clock finds that 12 more seconds have passed."""
    return count(0, 12)


def test_stops_when_time_runs_out(
    tools: Toolbox, test_cases: Dataset, slow_clock: Iterator[int]
) -> None:
    case = practice(test_cases, "never_settled")
    look = move(call("list_refunds", payment_id=case.payment_id))

    result = investigate(
        case.id,
        ScriptedModel(*[look] * 9),
        tools,
        clock=lambda: next(slow_clock),
    )

    assert result.stop_reason == "out_of_time"
    assert result.tool_calls < 8


def test_stops_when_the_cost_limit_is_reached(
    tools: Toolbox, test_cases: Dataset
) -> None:
    case = practice(test_cases, "never_settled")
    # 10,000 tokens in and 1,000 out cost $0.0225 at the scripted price.
    look = move(
        call("list_refunds", payment_id=case.payment_id), tokens=(10_000, 1_000)
    )

    result = investigate(
        case.id,
        ScriptedModel(*[look] * 9),
        tools,
        limits=Limits(cost_microusd=40_000),
    )

    assert result.stop_reason == "out_of_budget"
    assert result.cost_microusd == 45_000


# --- When things go wrong -----------------------------------------------------------


def test_a_bad_lookup_is_explained_to_the_model(
    tools: Toolbox, test_cases: Dataset
) -> None:
    case = practice(test_cases, "never_settled")
    model = ScriptedModel(
        move(
            call("get_case", case_id=""),
            call("calculate", add=[10.5]),
            call("list_refunds", wrong_name="x"),
            call("delete_everything"),
        ),
        answer(),
    )

    result = investigate(case.id, model, tools)

    replies = [m.text for m in model.seen[-1] if isinstance(m, ToolMessage)]
    assert len(replies) == 4
    assert all(reply.startswith("Error:") for reply in replies)
    assert result.stop_reason == "answered"


def test_a_busy_model_service_gives_unknown(
    tools: Toolbox, test_cases: Dataset
) -> None:
    case = practice(test_cases, "never_settled")

    result = run(tools, case, ModelRateLimitError("slow down"))

    assert (result.stop_reason, result.detail) == ("model_error", "ModelRateLimitError")


def test_a_bad_api_key_is_an_error_and_not_an_answer(
    tools: Toolbox, test_cases: Dataset
) -> None:
    case = practice(test_cases, "never_settled")

    with pytest.raises(ModelAuthenticationError):
        run(tools, case, ModelAuthenticationError("bad key"))


def test_a_missing_case_is_an_error(tools: Toolbox) -> None:
    with pytest.raises(LookupError, match="case_missing"):
        investigate("case_missing", ScriptedModel(), tools)


def test_there_is_room_to_check_both_halves_of_a_double_charge() -> None:
    """With 8 lookups the sample files' double charge was missed half the time.

    Gemini's dearest case with 8 cost 1.94 cents, so the money has to grow as well.
    """
    limits = Limits()

    assert limits.tool_calls == 12
    assert limits.cost_microusd == 30_000
