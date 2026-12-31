"""case files"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "s009"
down_revision = "s008"
branch_labels = None
depends_on = None

OLD_KINDS = (
    "kind IN ('customer', 'delivery', 'chat', 'policy', 'refund', 'bank', "
    "'authorisation', 'invoice', 'payment_receipt')"
)
NEW_KINDS = (
    "kind IN ('customer', 'order', 'payment', 'authorisation', 'invoice', 'refund', "
    "'bank', 'delivery', 'chat', 'policy')"
)
REASONS = (
    "reason IN ('GOODS_NOT_RECEIVED', 'REFUND_NOT_PROCESSED', 'CHARGED_TWICE', "
    "'NOT_RECOGNISED')"
)
OLD_STOPS = (
    "stop_reason IN ('decided', 'deadline_passed', 'no_reason', 'rejected', "
    "'reply_rejected', 'no_answer', 'out_of_time', 'out_of_budget', 'model_error')"
)
NEW_STOPS = (
    "stop_reason IN ('decided', 'not_open', 'deadline_passed', 'no_rule', "
    "'no_records', 'rejected', 'reply_rejected', 'no_answer', 'out_of_time', "
    "'out_of_budget', 'model_error')"
)


def refuse_unless_empty(because: str) -> None:
    """The records of one version can't be turned into the other's."""
    connection = op.get_bind()
    for table in ("answers.dispute_answer", "oppslab.proof_record"):
        if connection.scalar(sa.text(f"SELECT EXISTS (SELECT 1 FROM {table})")):
            raise RuntimeError(
                f"{table} still holds {because}. Nothing was changed. To start again "
                "with an empty database, run `docker compose down -v`"
            )


def replace_check(table: str, name: str, condition: str) -> None:
    op.drop_constraint(name, table, type_="check", schema="oppslab")
    op.create_check_constraint(name, table, condition, schema="oppslab")


def upgrade() -> None:
    refuse_unless_empty("the first version of the test disputes")

    op.add_column(
        "dispute_answer",
        sa.Column("reason", sa.Text(), nullable=False),
        schema="answers",
    )
    op.add_column(
        "dispute_answer",
        sa.Column("rule_id", sa.Text(), nullable=False),
        schema="answers",
    )
    op.add_column(
        "dispute_answer",
        sa.Column("missing_proof", postgresql.ARRAY(sa.Text()), nullable=False),
        schema="answers",
    )
    op.create_check_constraint(
        "reason_allowed", "dispute_answer", REASONS, schema="answers"
    )
    op.create_check_constraint(
        "missing_only_when_proof_is_needed",
        "dispute_answer",
        "(choice = 'MORE_PROOF') = (cardinality(missing_proof) > 0)",
        schema="answers",
    )

    op.add_column(
        "dispute", sa.Column("network", sa.Text(), nullable=True), schema="oppslab"
    )
    op.add_column(
        "dispute", sa.Column("gateway_code", sa.Text(), nullable=True), schema="oppslab"
    )
    # Dropping a column drops the checks on it as well.
    op.drop_column("dispute", "reason", schema="oppslab")
    op.drop_column("dispute", "method", schema="oppslab")
    op.drop_column("dispute", "order_id", schema="oppslab")

    op.add_column(
        "dispute_run",
        sa.Column("explained_by", sa.Text(), nullable=True),
        schema="oppslab",
    )
    replace_check("dispute_run", "stop_reason_allowed", NEW_STOPS)

    op.alter_column(
        "proof_record",
        "customer_id",
        existing_type=sa.Text(),
        nullable=True,
        schema="oppslab",
    )
    replace_check("proof_record", "kind_allowed", NEW_KINDS)


def downgrade() -> None:
    refuse_unless_empty("the newer test disputes")

    replace_check("proof_record", "kind_allowed", OLD_KINDS)
    op.alter_column(
        "proof_record",
        "customer_id",
        existing_type=sa.Text(),
        nullable=False,
        schema="oppslab",
    )
    replace_check("dispute_run", "stop_reason_allowed", OLD_STOPS)
    op.drop_column("dispute_run", "explained_by", schema="oppslab")
    for name in ("order_id", "method", "reason"):
        op.add_column(
            "dispute", sa.Column(name, sa.Text(), nullable=True), schema="oppslab"
        )
    op.create_check_constraint(
        "method_allowed", "dispute", "method IN ('card', 'upi')", schema="oppslab"
    )
    op.create_check_constraint("reason_allowed", "dispute", REASONS, schema="oppslab")
    op.drop_column("dispute", "gateway_code", schema="oppslab")
    op.drop_column("dispute", "network", schema="oppslab")
    for name in ("missing_proof", "rule_id", "reason"):
        op.drop_column("dispute_answer", name, schema="answers")
