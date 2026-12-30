"""money records and answer key"""

import sqlalchemy as sa
from alembic import op
from psycopg import sql
from sqlalchemy.dialects import postgresql

from shortstop.config import Settings

revision = "s001"
down_revision = None
branch_labels = None
depends_on = None

MONEY_TABLES = (
    "payment",
    "refund",
    "settlement_line",
    "ledger_entry",
    "mismatch_case",
)


def execute(statement: str, **names: sql.Composable) -> None:
    # Escaped, or SQLAlchemy would read ":word" inside a password as a parameter.
    op.execute(sql.SQL(statement).format(**names).as_string().replace(":", r"\:"))


def agent_login() -> tuple[sql.Identifier, sql.Literal, str]:
    url = sa.make_url(Settings().agent_database_url)
    if not url.username or not url.password:
        raise ValueError("AGENT_DATABASE_URL needs a username and a password")
    return sql.Identifier(url.username), sql.Literal(url.password), url.username


def create_agent_login() -> None:
    """Let the agent read the money records, one named table at a time.

    A login belongs to the whole server, not to one database, so it may exist already.
    Nothing is granted on the answers schema, which is what keeps the key hidden.
    """
    role, password, username = agent_login()
    exists = op.get_bind().scalar(
        sa.text("SELECT 1 FROM pg_roles WHERE rolname = :name"), {"name": username}
    )
    verb = "ALTER" if exists else "CREATE"
    execute(
        f"{verb} ROLE {{role}} LOGIN PASSWORD {{password}}",
        role=role,
        password=password,
    )
    execute("ALTER ROLE {role} SET default_transaction_read_only = on", role=role)
    for table in MONEY_TABLES:
        execute(
            "GRANT SELECT ON {table} TO {role}", table=sql.Identifier(table), role=role
        )


def upgrade() -> None:
    op.execute("CREATE SCHEMA answers")
    op.create_table(
        "ledger_entry",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("reference", sa.Text(), nullable=False),
        sa.Column("account_number", sa.Text(), nullable=False),
        sa.Column("entry_type", sa.Text(), nullable=False),
        sa.Column("amount_paise", sa.BigInteger(), nullable=False),
        sa.Column("entry_date", sa.Date(), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.CheckConstraint(
            "(entry_type = 'PAYMENT') = (amount_paise > 0) AND amount_paise <> 0",
            name="sign_matches_type",
        ),
        sa.CheckConstraint(
            "entry_type IN ('PAYMENT', 'FEE', 'REFUND', 'TRANSFER')",
            name="entry_type_allowed",
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_ledger_entry_reference"), "ledger_entry", ["reference"], unique=False
    )
    op.create_table(
        "mismatch_case",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("balancetrail_run_id", sa.Uuid(), nullable=False),
        sa.Column("balancetrail_item_ref", sa.Text(), nullable=False),
        sa.Column("settlement_id", sa.Text(), nullable=True),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("transaction_id", sa.Text(), nullable=True),
        sa.Column("account_number", sa.Text(), nullable=True),
        sa.Column("gateway_amount_paise", sa.BigInteger(), nullable=True),
        sa.Column("gateway_date", sa.Date(), nullable=True),
        sa.Column("ledger_transaction_id", sa.Text(), nullable=True),
        sa.Column("ledger_account_number", sa.Text(), nullable=True),
        sa.Column("ledger_amount_paise", sa.BigInteger(), nullable=True),
        sa.Column("ledger_date", sa.Date(), nullable=True),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column(
            "difference_paise",
            sa.BigInteger(),
            sa.Computed(
                "COALESCE(ledger_amount_paise, 0) - COALESCE(gateway_amount_paise, 0)",
                persisted=True,
            ),
            nullable=False,
        ),
        sa.CheckConstraint(
            "status IN ('AMOUNT_MISMATCH', 'ACCOUNT_MISMATCH', 'DATE_MISMATCH', 'MISSING_IN_LEDGER', 'MISSING_IN_GATEWAY')",
            name="status_allowed",
        ),
        sa.PrimaryKeyConstraint("id"),
        sa.UniqueConstraint("balancetrail_run_id", "balancetrail_item_ref"),
    )
    op.create_table(
        "payment",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("order_id", sa.Text(), nullable=False),
        sa.Column("customer_id", sa.Text(), nullable=False),
        sa.Column("account_number", sa.Text(), nullable=False),
        sa.Column("amount_paise", sa.BigInteger(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("method", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("amount_paise > 0", name="amount_positive"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_payment_customer_id"), "payment", ["customer_id"], unique=False
    )
    op.create_index(op.f("ix_payment_order_id"), "payment", ["order_id"], unique=False)
    op.create_table(
        "settlement_line",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("entity_id", sa.Text(), nullable=False),
        sa.Column("type", sa.Text(), nullable=False),
        sa.Column("debit", sa.BigInteger(), nullable=False),
        sa.Column("credit", sa.BigInteger(), nullable=False),
        sa.Column("amount", sa.BigInteger(), nullable=False),
        sa.Column("currency", sa.Text(), nullable=False),
        sa.Column("fee", sa.BigInteger(), nullable=False),
        sa.Column("tax", sa.BigInteger(), nullable=False),
        sa.Column("on_hold", sa.Boolean(), nullable=False),
        sa.Column("settled", sa.Boolean(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("settled_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("settlement_id", sa.Text(), nullable=True),
        sa.Column("posted_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("credit_type", sa.Text(), nullable=True),
        sa.Column("description", sa.Text(), nullable=True),
        sa.Column("notes", sa.Text(), nullable=True),
        sa.Column("payment_id", sa.Text(), nullable=True),
        sa.Column("settlement_utr", sa.Text(), nullable=True),
        sa.Column("order_id", sa.Text(), nullable=True),
        sa.Column("order_receipt", sa.Text(), nullable=True),
        sa.Column("method", sa.Text(), nullable=True),
        sa.Column("card_network", sa.Text(), nullable=True),
        sa.Column("card_issuer", sa.Text(), nullable=True),
        sa.Column("card_type", sa.Text(), nullable=True),
        sa.Column("dispute_id", sa.Text(), nullable=True),
        sa.CheckConstraint(
            "type IN ('payment', 'refund', 'transfer', 'adjustment')",
            name="type_allowed",
        ),
        sa.CheckConstraint(
            "amount >= 0 AND fee >= 0 AND tax >= 0 AND debit >= 0 AND credit >= 0",
            name="amounts_not_negative",
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_settlement_line_entity_id"),
        "settlement_line",
        ["entity_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_settlement_line_payment_id"),
        "settlement_line",
        ["payment_id"],
        unique=False,
    )
    op.create_index(
        op.f("ix_settlement_line_settlement_id"),
        "settlement_line",
        ["settlement_id"],
        unique=False,
    )
    op.create_table(
        "answer_key",
        sa.Column("case_id", sa.Text(), nullable=False),
        sa.Column("split", sa.Text(), nullable=False),
        sa.Column("primary_cause", sa.Text(), nullable=False),
        sa.Column("variant", sa.Text(), nullable=False),
        sa.Column("unexplained_paise", sa.BigInteger(), nullable=False),
        sa.CheckConstraint(
            "(primary_cause = 'UNKNOWN') = (unexplained_paise <> 0)",
            name="only_unknown_is_unexplained",
        ),
        sa.CheckConstraint(
            "primary_cause IN ('FEE_DEDUCTED', 'REFUND_NETTED', 'DISPUTE_DEDUCTED', 'SETTLED_LATER', 'PAID_TWICE', 'WRONG_REFERENCE', 'LEDGER_ERROR', 'UNKNOWN')",
            name="primary_cause_allowed",
        ),
        sa.CheckConstraint("split IN ('practice', 'locked')", name="split_allowed"),
        sa.ForeignKeyConstraint(
            ["case_id"],
            ["mismatch_case.id"],
        ),
        sa.PrimaryKeyConstraint("case_id"),
        schema="answers",
    )
    op.create_table(
        "refund",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("payment_id", sa.Text(), nullable=False),
        sa.Column("amount_paise", sa.BigInteger(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("amount_paise > 0", name="amount_positive"),
        sa.ForeignKeyConstraint(
            ["payment_id"],
            ["payment.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_refund_payment_id"), "refund", ["payment_id"], unique=False
    )
    op.create_table(
        "answer_component",
        sa.Column("case_id", sa.Text(), nullable=False),
        sa.Column("position", sa.BigInteger(), nullable=False),
        sa.Column("cause", sa.Text(), nullable=False),
        sa.Column("amount_paise", sa.BigInteger(), nullable=False),
        sa.Column("evidence_ids", postgresql.ARRAY(sa.Text()), nullable=False),
        sa.CheckConstraint(
            "cause IN ('FEE_DEDUCTED', 'REFUND_NETTED', 'DISPUTE_DEDUCTED', 'SETTLED_LATER', 'PAID_TWICE', 'WRONG_REFERENCE', 'LEDGER_ERROR')",
            name="cause_allowed",
        ),
        sa.ForeignKeyConstraint(
            ["case_id"],
            ["answers.answer_key.case_id"],
        ),
        sa.PrimaryKeyConstraint("case_id", "position"),
        schema="answers",
    )
    create_agent_login()


def downgrade() -> None:
    op.drop_table("answer_component", schema="answers")
    op.drop_index(op.f("ix_refund_payment_id"), table_name="refund")
    op.drop_table("refund")
    op.drop_table("answer_key", schema="answers")
    op.drop_index(
        op.f("ix_settlement_line_settlement_id"), table_name="settlement_line"
    )
    op.drop_index(op.f("ix_settlement_line_payment_id"), table_name="settlement_line")
    op.drop_index(op.f("ix_settlement_line_entity_id"), table_name="settlement_line")
    op.drop_table("settlement_line")
    op.drop_index(op.f("ix_payment_order_id"), table_name="payment")
    op.drop_index(op.f("ix_payment_customer_id"), table_name="payment")
    op.drop_table("payment")
    op.drop_table("mismatch_case")
    op.drop_index(op.f("ix_ledger_entry_reference"), table_name="ledger_entry")
    op.drop_table("ledger_entry")
    op.execute("DROP SCHEMA answers")
