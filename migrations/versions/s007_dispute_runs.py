"""dispute runs"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "s007"
down_revision = "s006"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "dispute_run",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("dispute_id", sa.Text(), nullable=False),
        sa.Column("model", sa.Text(), nullable=False),
        sa.Column("prompt_version", sa.Text(), nullable=False),
        sa.Column("rulebook_version", sa.Text(), nullable=False),
        sa.Column("choice", sa.Text(), nullable=True),
        sa.Column("model_choice", sa.Text(), nullable=True),
        sa.Column("stop_reason", sa.Text(), nullable=False),
        sa.Column("detail", sa.Text(), nullable=True),
        sa.Column("why", sa.Text(), nullable=True),
        sa.Column("evidence_ids", postgresql.ARRAY(sa.Text()), nullable=False),
        sa.Column("missing", postgresql.ARRAY(sa.Text()), nullable=False),
        sa.Column("reply", sa.Text(), nullable=True),
        sa.Column("input_tokens", sa.BigInteger(), nullable=False),
        sa.Column("output_tokens", sa.BigInteger(), nullable=False),
        sa.Column("cost_microusd", sa.BigInteger(), nullable=False),
        sa.Column("duration_ms", sa.BigInteger(), nullable=False),
        sa.Column("steps", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.text("now()"),
            nullable=False,
        ),
        sa.CheckConstraint(
            "choice IN ('FIGHT', 'ACCEPT', 'MORE_PROOF')", name="choice_allowed"
        ),
        sa.CheckConstraint(
            "model_choice IN ('FIGHT', 'ACCEPT', 'MORE_PROOF')",
            name="model_choice_allowed",
        ),
        sa.CheckConstraint(
            "stop_reason IN ('decided', 'deadline_passed', 'no_reason', 'rejected', 'reply_rejected', 'no_answer', 'out_of_time', 'out_of_budget', 'model_error')",
            name="stop_reason_allowed",
        ),
        sa.ForeignKeyConstraint(
            ["dispute_id"],
            ["oppslab.dispute.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
        schema="oppslab",
    )
    op.create_index(
        op.f("ix_oppslab_dispute_run_dispute_id"),
        "dispute_run",
        ["dispute_id"],
        unique=False,
        schema="oppslab",
    )


def downgrade() -> None:
    op.drop_index(
        op.f("ix_oppslab_dispute_run_dispute_id"),
        table_name="dispute_run",
        schema="oppslab",
    )
    op.drop_table("dispute_run", schema="oppslab")
