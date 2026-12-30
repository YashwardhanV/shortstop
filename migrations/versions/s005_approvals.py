"""approvals"""

import sqlalchemy as sa
from alembic import op

revision = "s005"
down_revision = "s004"
branch_labels = None
depends_on = None

# These rows are the record of what happened, so nobody may change or delete them.
HISTORY = ("proposal", "guard_decision", "approval", "audit_event")


def upgrade() -> None:
    op.create_table(
        "approval",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("proposal_id", sa.Uuid(), nullable=False),
        sa.Column("approved_by", sa.Text(), nullable=False),
        sa.Column("fingerprint", sa.Text(), nullable=False),
        sa.Column("approved_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["proposal_id"],
            ["proposal.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_approval_proposal_id"), "approval", ["proposal_id"], unique=False
    )
    op.create_table(
        "audit_event",
        sa.Column("id", sa.BigInteger(), nullable=False),
        sa.Column("proposal_id", sa.Uuid(), nullable=False),
        sa.Column("state", sa.Text(), nullable=False),
        sa.Column("actor", sa.Text(), nullable=False),
        sa.Column("detail", sa.Text(), nullable=False),
        sa.Column("at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "state IN ('proposed', 'allowed', 'held', 'blocked', 'approved', 'rejected', 'sending', 'done', 'failed', 'unclear')",
            name="state_allowed",
        ),
        sa.ForeignKeyConstraint(
            ["proposal_id"],
            ["proposal.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_audit_event_proposal_id"), "audit_event", ["proposal_id"], unique=False
    )
    op.create_table(
        "proposal_state",
        sa.Column("proposal_id", sa.Uuid(), nullable=False),
        sa.Column("state", sa.Text(), nullable=False),
        sa.Column("attempts", sa.BigInteger(), nullable=False),
        sa.Column("sent_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("refund_id", sa.Text(), nullable=True),
        sa.CheckConstraint(
            "state IN ('proposed', 'allowed', 'held', 'blocked', 'approved', 'rejected', 'sending', 'done', 'failed', 'unclear')",
            name="state_allowed",
        ),
        sa.ForeignKeyConstraint(
            ["proposal_id"],
            ["proposal.id"],
        ),
        sa.PrimaryKeyConstraint("proposal_id"),
    )
    op.create_index(
        op.f("ix_proposal_state_state"), "proposal_state", ["state"], unique=False
    )
    # Proposals from before this table existed.
    op.execute(
        """
        INSERT INTO proposal_state (proposal_id, state, attempts)
        SELECT p.id,
               CASE d.outcome WHEN 'ALLOW' THEN 'allowed' WHEN 'HOLD' THEN 'held'
                              WHEN 'BLOCK' THEN 'blocked' ELSE 'proposed' END,
               0
        FROM proposal p LEFT JOIN guard_decision d ON d.proposal_id = p.id
        """
    )
    op.execute(
        """
        CREATE FUNCTION refuse_change() RETURNS trigger LANGUAGE plpgsql AS $$
        BEGIN
            RAISE EXCEPTION '% can only be added to', TG_TABLE_NAME;
        END $$
        """
    )
    for table in HISTORY:
        op.execute(
            f"CREATE TRIGGER only_add BEFORE UPDATE OR DELETE ON {table} "
            "FOR EACH ROW EXECUTE FUNCTION refuse_change()"
        )


def downgrade() -> None:
    for table in HISTORY:
        op.execute(f"DROP TRIGGER only_add ON {table}")
    op.execute("DROP FUNCTION refuse_change()")
    op.drop_index(op.f("ix_proposal_state_state"), table_name="proposal_state")
    op.drop_table("proposal_state")
    op.drop_index(op.f("ix_audit_event_proposal_id"), table_name="audit_event")
    op.drop_table("audit_event")
    op.drop_index(op.f("ix_approval_proposal_id"), table_name="approval")
    op.drop_table("approval")
