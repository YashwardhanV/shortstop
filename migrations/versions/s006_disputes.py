"""disputes"""

import sqlalchemy as sa
from alembic import op
from psycopg import sql
from sqlalchemy.dialects import postgresql

from shortstop.config import Settings

revision = "s006"
down_revision = "s005"
branch_labels = None
depends_on = None


def agent() -> str:
    username = sa.make_url(Settings().agent_database_url).username
    return sql.Identifier(username or "").as_string()


def upgrade() -> None:
    op.execute("CREATE SCHEMA oppslab")
    op.create_table(
        "dispute",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("payment_id", sa.Text(), nullable=False),
        sa.Column("order_id", sa.Text(), nullable=True),
        sa.Column("customer_id", sa.Text(), nullable=True),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column("method", sa.Text(), nullable=True),
        sa.Column("amount_paise", sa.BigInteger(), nullable=False),
        sa.Column("amount_deducted_paise", sa.BigInteger(), nullable=False),
        sa.Column("reason_code", sa.Text(), nullable=False),
        sa.Column("phase", sa.Text(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("respond_by", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("method IN ('card', 'upi')", name="method_allowed"),
        sa.CheckConstraint(
            "reason IN ('GOODS_NOT_RECEIVED', 'REFUND_NOT_PROCESSED', 'CHARGED_TWICE', 'NOT_RECOGNISED')",
            name="reason_allowed",
        ),
        sa.CheckConstraint("amount_paise > 0", name="amount_positive"),
        sa.PrimaryKeyConstraint("id"),
        schema="oppslab",
    )
    op.create_index(
        op.f("ix_oppslab_dispute_customer_id"),
        "dispute",
        ["customer_id"],
        unique=False,
        schema="oppslab",
    )
    op.create_index(
        op.f("ix_oppslab_dispute_payment_id"),
        "dispute",
        ["payment_id"],
        unique=False,
        schema="oppslab",
    )
    op.create_table(
        "proof_record",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("customer_id", sa.Text(), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("happened_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("details", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.CheckConstraint(
            "kind IN ('customer', 'delivery', 'chat', 'policy', 'refund', 'bank', 'authorisation', 'invoice', 'payment_receipt')",
            name="kind_allowed",
        ),
        sa.PrimaryKeyConstraint("id"),
        schema="oppslab",
    )
    op.create_index(
        op.f("ix_oppslab_proof_record_customer_id"),
        "proof_record",
        ["customer_id"],
        unique=False,
        schema="oppslab",
    )
    op.create_table(
        "dispute_answer",
        sa.Column("dispute_id", sa.Text(), nullable=False),
        sa.Column("split", sa.Text(), nullable=False),
        sa.Column("choice", sa.Text(), nullable=False),
        sa.Column("variant", sa.Text(), nullable=False),
        sa.Column("evidence_ids", postgresql.ARRAY(sa.Text()), nullable=False),
        sa.CheckConstraint(
            "choice IN ('FIGHT', 'ACCEPT', 'MORE_PROOF')", name="choice_allowed"
        ),
        sa.CheckConstraint("split IN ('practice', 'locked')", name="split_allowed"),
        sa.ForeignKeyConstraint(
            ["dispute_id"],
            ["oppslab.dispute.id"],
        ),
        sa.PrimaryKeyConstraint("dispute_id"),
        schema="answers",
    )

    # The first migration made this login. It may read these two tables and no more.
    op.execute(f"GRANT USAGE ON SCHEMA oppslab TO {agent()}")
    op.execute(f"GRANT SELECT ON oppslab.dispute, oppslab.proof_record TO {agent()}")


def downgrade() -> None:
    op.drop_table("dispute_answer", schema="answers")
    op.drop_index(
        op.f("ix_oppslab_proof_record_customer_id"),
        table_name="proof_record",
        schema="oppslab",
    )
    op.drop_table("proof_record", schema="oppslab")
    op.drop_index(
        op.f("ix_oppslab_dispute_payment_id"), table_name="dispute", schema="oppslab"
    )
    op.drop_index(
        op.f("ix_oppslab_dispute_customer_id"), table_name="dispute", schema="oppslab"
    )
    op.drop_table("dispute", schema="oppslab")
    op.execute("DROP SCHEMA oppslab")
