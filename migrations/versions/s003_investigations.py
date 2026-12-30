"""investigations"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "s003"
down_revision = "s002"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "investigation",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("case_id", sa.Text(), nullable=False),
        sa.Column("model", sa.Text(), nullable=False),
        sa.Column("prompt_version", sa.Text(), nullable=False),
        sa.Column("stop_reason", sa.Text(), nullable=False),
        sa.Column("detail", sa.Text(), nullable=True),
        sa.Column("explanation", sa.Text(), nullable=True),
        sa.Column("confidence", sa.Text(), nullable=True),
        sa.Column("tool_calls", sa.BigInteger(), nullable=False),
        sa.Column("input_tokens", sa.BigInteger(), nullable=False),
        sa.Column("output_tokens", sa.BigInteger(), nullable=False),
        sa.Column("cost_microusd", sa.BigInteger(), nullable=False),
        sa.Column("duration_ms", sa.BigInteger(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "stop_reason IN ('answered', 'rejected', 'no_answer', 'out_of_time', 'out_of_budget', 'model_error')",
            name="stop_reason_allowed",
        ),
        sa.ForeignKeyConstraint(
            ["case_id"],
            ["mismatch_case.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_investigation_case_id"), "investigation", ["case_id"], unique=False
    )
    op.create_table(
        "investigation_finding",
        sa.Column("investigation_id", sa.Uuid(), nullable=False),
        sa.Column("position", sa.BigInteger(), nullable=False),
        sa.Column("cause", sa.Text(), nullable=False),
        sa.Column("action", sa.Text(), nullable=False),
        sa.Column("amount_paise", sa.BigInteger(), nullable=False),
        sa.Column("evidence_ids", postgresql.ARRAY(sa.Text()), nullable=False),
        sa.CheckConstraint(
            "action IN ('RECORD_FEE', 'LINK_REFUND', 'LINK_DISPUTE', 'WAIT_AND_RECHECK', 'REFUND_ONE_PAYMENT', 'LINK_RECORDS', 'CORRECT_LEDGER', 'SEND_TO_PERSON')",
            name="action_allowed",
        ),
        sa.CheckConstraint(
            "cause IN ('FEE_DEDUCTED', 'REFUND_NETTED', 'DISPUTE_DEDUCTED', 'SETTLED_LATER', 'PAID_TWICE', 'WRONG_REFERENCE', 'LEDGER_ERROR')",
            name="cause_allowed",
        ),
        sa.ForeignKeyConstraint(
            ["investigation_id"],
            ["investigation.id"],
        ),
        sa.PrimaryKeyConstraint("investigation_id", "position"),
    )
    op.create_table(
        "investigation_step",
        sa.Column("investigation_id", sa.Uuid(), nullable=False),
        sa.Column("position", sa.BigInteger(), nullable=False),
        sa.Column("kind", sa.Text(), nullable=False),
        sa.Column("content", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.CheckConstraint("kind IN ('model', 'tool')", name="kind_allowed"),
        sa.ForeignKeyConstraint(
            ["investigation_id"],
            ["investigation.id"],
        ),
        sa.PrimaryKeyConstraint("investigation_id", "position"),
    )


def downgrade() -> None:
    op.drop_table("investigation_step")
    op.drop_table("investigation_finding")
    op.drop_index(op.f("ix_investigation_case_id"), table_name="investigation")
    op.drop_table("investigation")
