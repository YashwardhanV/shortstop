"""dispute answers"""

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision = "s008"
down_revision = "s007"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "proof_file",
        sa.Column("sha256", sa.Text(), nullable=False),
        sa.Column("record_id", sa.Text(), nullable=False),
        sa.Column("image", sa.LargeBinary(), nullable=False),
        sa.ForeignKeyConstraint(
            ["record_id"],
            ["oppslab.proof_record.id"],
        ),
        sa.PrimaryKeyConstraint("sha256"),
        schema="oppslab",
    )
    op.create_table(
        "draft",
        sa.Column("proposal_id", sa.Uuid(), nullable=False),
        sa.Column("documents", postgresql.JSONB(astext_type=sa.Text()), nullable=False),
        sa.Column("saved_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(
            ["proposal_id"],
            ["proposal.id"],
        ),
        sa.PrimaryKeyConstraint("proposal_id"),
        schema="oppslab",
    )
    op.add_column("proposal", sa.Column("dispute_id", sa.Text(), nullable=True))
    op.add_column("proposal", sa.Column("dispute_run_id", sa.Uuid(), nullable=True))
    op.add_column("proposal", sa.Column("content", sa.Text(), nullable=True))
    op.alter_column("proposal", "case_id", existing_type=sa.TEXT(), nullable=True)
    op.create_index(
        op.f("ix_proposal_dispute_id"), "proposal", ["dispute_id"], unique=False
    )
    op.create_unique_constraint(
        "proposal_dispute_run_id_key", "proposal", ["dispute_run_id"]
    )
    op.create_check_constraint(
        "one_case_or_one_dispute", "proposal", "num_nonnulls(case_id, dispute_id) = 1"
    )


def downgrade() -> None:
    op.drop_constraint("one_case_or_one_dispute", "proposal", type_="check")
    op.drop_constraint("proposal_dispute_run_id_key", "proposal", type_="unique")
    op.drop_index(op.f("ix_proposal_dispute_id"), table_name="proposal")
    op.alter_column("proposal", "case_id", existing_type=sa.TEXT(), nullable=False)
    op.drop_column("proposal", "content")
    op.drop_column("proposal", "dispute_run_id")
    op.drop_column("proposal", "dispute_id")
    op.drop_table("draft", schema="oppslab")
    op.drop_table("proof_file", schema="oppslab")
