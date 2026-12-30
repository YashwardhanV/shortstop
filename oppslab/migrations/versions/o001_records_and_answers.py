"""records and answers"""

import sqlalchemy as sa
from alembic import op
from psycopg import sql
from sqlalchemy.dialects import postgresql

from oppslab.config import Settings

revision = "o001"
down_revision = None
branch_labels = None
depends_on = None

RECORD_TABLES = (
    "customer",
    "customer_order",
    "payment",
    "authorisation",
    "invoice",
    "refund",
    "statement_line",
    "shipment",
    "courier_event",
    "chat_message",
    "store_policy",
    "dispute",
)


def execute(statement: str, **names: sql.Composable) -> None:
    # Escaped, or SQLAlchemy would read ":word" inside a password as a parameter.
    op.execute(sql.SQL(statement).format(**names).as_string().replace(":", r"\:"))


def create_agent_login() -> None:
    """Let the agent read the records, one named table at a time.

    A login belongs to the whole server, not to one database, so it may exist already.
    Nothing is granted on the answers schema, which is what keeps the answers hidden.
    """
    url = sa.make_url(Settings().agent_database_url)
    if not url.username or not url.password:
        raise ValueError("AGENT_DATABASE_URL needs a username and a password")
    role = sql.Identifier(url.username)
    exists = op.get_bind().scalar(
        sa.text("SELECT 1 FROM pg_roles WHERE rolname = :name"), {"name": url.username}
    )
    execute(
        f"{'ALTER' if exists else 'CREATE'} ROLE {{role}} LOGIN PASSWORD {{password}}",
        role=role,
        password=sql.Literal(url.password),
    )
    execute("ALTER ROLE {role} SET default_transaction_read_only = on", role=role)
    for table in RECORD_TABLES:
        execute(
            "GRANT SELECT ON {table} TO {role}", table=sql.Identifier(table), role=role
        )


def upgrade() -> None:
    op.execute("CREATE SCHEMA answers")
    op.create_table(
        "customer",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("name", sa.Text(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_table(
        "dispute",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("payment_id", sa.Text(), nullable=False),
        sa.Column("amount_paise", sa.BigInteger(), nullable=False),
        sa.Column("currency", sa.Text(), nullable=False),
        sa.Column("amount_deducted_paise", sa.BigInteger(), nullable=False),
        sa.Column("network", sa.Text(), nullable=True),
        sa.Column("gateway_code", sa.Text(), nullable=True),
        sa.Column("reason_code", sa.Text(), nullable=False),
        sa.Column("reason_description", sa.Text(), nullable=True),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("phase", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("respond_by", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "phase IN ('fraud', 'retrieval', 'chargeback', 'pre_arbitration', 'arbitration')",
            name="phase_allowed",
        ),
        sa.CheckConstraint(
            "status IN ('open', 'under_review', 'won', 'lost', 'closed')",
            name="status_allowed",
        ),
        sa.CheckConstraint("amount_deducted_paise >= 0", name="deducted_not_negative"),
        sa.CheckConstraint("amount_paise > 0", name="amount_positive"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_dispute_payment_id"), "dispute", ["payment_id"], unique=False
    )
    op.create_table(
        "statement_line",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("bank_reference", sa.Text(), nullable=False),
        sa.Column("amount_paise", sa.BigInteger(), nullable=False),
        sa.Column("description", sa.Text(), nullable=False),
        sa.Column("posted_on", sa.Date(), nullable=False),
        sa.CheckConstraint("amount_paise > 0", name="amount_positive"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_statement_line_bank_reference"),
        "statement_line",
        ["bank_reference"],
        unique=False,
    )
    op.create_table(
        "store_policy",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("title", sa.Text(), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("valid_from", sa.Date(), nullable=False),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_table(
        "dispute_answer",
        sa.Column("dispute_id", sa.Text(), nullable=False),
        sa.Column("split", sa.Text(), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("recommendation", sa.Text(), nullable=False),
        sa.Column("rule_id", sa.Text(), nullable=False),
        sa.Column("variant", sa.Text(), nullable=False),
        sa.Column("evidence_ids", postgresql.ARRAY(sa.Text()), nullable=False),
        sa.Column("missing_proof", postgresql.ARRAY(sa.Text()), nullable=False),
        sa.CheckConstraint(
            "(recommendation = 'NEEDS_PROOF') = (cardinality(missing_proof) > 0)",
            name="missing_only_when_proof_is_needed",
        ),
        sa.CheckConstraint(
            "reason IN ('GOODS_NOT_RECEIVED', 'REFUND_NOT_PROCESSED', 'CHARGED_TWICE', 'NOT_RECOGNISED')",
            name="reason_allowed",
        ),
        sa.CheckConstraint(
            "recommendation IN ('FIGHT', 'ACCEPT', 'NEEDS_PROOF')",
            name="recommendation_allowed",
        ),
        sa.CheckConstraint("split IN ('practice', 'locked')", name="split_allowed"),
        sa.ForeignKeyConstraint(
            ["dispute_id"],
            ["dispute.id"],
        ),
        sa.PrimaryKeyConstraint("dispute_id"),
        schema="answers",
    )
    op.create_table(
        "customer_order",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("customer_id", sa.Text(), nullable=False),
        sa.Column("item", sa.Text(), nullable=False),
        sa.Column("amount_paise", sa.BigInteger(), nullable=False),
        sa.Column("address", sa.Text(), nullable=False),
        sa.Column("pincode", sa.Text(), nullable=False),
        sa.Column("placed_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("amount_paise > 0", name="amount_positive"),
        sa.ForeignKeyConstraint(
            ["customer_id"],
            ["customer.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_customer_order_customer_id"),
        "customer_order",
        ["customer_id"],
        unique=False,
    )
    op.create_table(
        "chat_message",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("order_id", sa.Text(), nullable=False),
        sa.Column("sender", sa.Text(), nullable=False),
        sa.Column("text", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("sender IN ('CUSTOMER', 'STORE')", name="sender_allowed"),
        sa.ForeignKeyConstraint(
            ["order_id"],
            ["customer_order.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_chat_message_order_id"), "chat_message", ["order_id"], unique=False
    )
    op.create_table(
        "payment",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("order_id", sa.Text(), nullable=False),
        sa.Column("customer_id", sa.Text(), nullable=False),
        sa.Column("amount_paise", sa.BigInteger(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("network", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("amount_paise > 0", name="amount_positive"),
        sa.ForeignKeyConstraint(
            ["customer_id"],
            ["customer.id"],
        ),
        sa.ForeignKeyConstraint(
            ["order_id"],
            ["customer_order.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_payment_customer_id"), "payment", ["customer_id"], unique=False
    )
    op.create_index(op.f("ix_payment_order_id"), "payment", ["order_id"], unique=False)
    op.create_table(
        "shipment",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("order_id", sa.Text(), nullable=False),
        sa.Column("direction", sa.Text(), nullable=False),
        sa.Column("courier", sa.Text(), nullable=False),
        sa.Column("tracking_number", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "direction IN ('TO_CUSTOMER', 'RETURN')", name="direction_allowed"
        ),
        sa.ForeignKeyConstraint(
            ["order_id"],
            ["customer_order.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_shipment_order_id"), "shipment", ["order_id"], unique=False
    )
    op.create_index(
        op.f("ix_shipment_tracking_number"),
        "shipment",
        ["tracking_number"],
        unique=False,
    )
    op.create_table(
        "authorisation",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("payment_id", sa.Text(), nullable=False),
        sa.Column("factor", sa.Text(), nullable=False),
        sa.Column("result", sa.Text(), nullable=False),
        sa.Column("device_id", sa.Text(), nullable=False),
        sa.Column("city", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "factor IN ('UPI_PIN', 'OTP', 'NONE')", name="factor_allowed"
        ),
        sa.CheckConstraint("result IN ('APPROVED', 'DECLINED')", name="result_allowed"),
        sa.ForeignKeyConstraint(
            ["payment_id"],
            ["payment.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_authorisation_device_id"), "authorisation", ["device_id"], unique=False
    )
    op.create_index(
        op.f("ix_authorisation_payment_id"),
        "authorisation",
        ["payment_id"],
        unique=False,
    )
    op.create_table(
        "courier_event",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("shipment_id", sa.Text(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("pincode", sa.Text(), nullable=False),
        sa.Column("handover_proof", sa.Text(), nullable=True),
        sa.Column("note", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint(
            "handover_proof IN ('OTP', 'SIGNATURE')", name="handover_proof_allowed"
        ),
        sa.CheckConstraint(
            "handover_proof IS NULL OR status = 'DELIVERED'",
            name="handover_only_on_delivery",
        ),
        sa.CheckConstraint(
            "status IN ('PICKED_UP', 'IN_TRANSIT', 'OUT_FOR_DELIVERY', 'DELIVERED', 'LOST', 'RETURNED_TO_SENDER')",
            name="status_allowed",
        ),
        sa.ForeignKeyConstraint(
            ["shipment_id"],
            ["shipment.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_courier_event_shipment_id"),
        "courier_event",
        ["shipment_id"],
        unique=False,
    )
    op.create_table(
        "invoice",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("order_id", sa.Text(), nullable=False),
        sa.Column("payment_id", sa.Text(), nullable=False),
        sa.Column("amount_paise", sa.BigInteger(), nullable=False),
        sa.Column("issued_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("amount_paise > 0", name="amount_positive"),
        sa.ForeignKeyConstraint(
            ["order_id"],
            ["customer_order.id"],
        ),
        sa.ForeignKeyConstraint(
            ["payment_id"],
            ["payment.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(op.f("ix_invoice_order_id"), "invoice", ["order_id"], unique=False)
    op.create_index(
        op.f("ix_invoice_payment_id"), "invoice", ["payment_id"], unique=False
    )
    op.create_table(
        "refund",
        sa.Column("id", sa.Text(), nullable=False),
        sa.Column("payment_id", sa.Text(), nullable=False),
        sa.Column("amount_paise", sa.BigInteger(), nullable=False),
        sa.Column("status", sa.Text(), nullable=False),
        sa.Column("bank_reference", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("status IN ('processed', 'failed')", name="status_allowed"),
        sa.CheckConstraint("amount_paise > 0", name="amount_positive"),
        sa.ForeignKeyConstraint(
            ["payment_id"],
            ["payment.id"],
        ),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index(
        op.f("ix_refund_bank_reference"), "refund", ["bank_reference"], unique=False
    )
    op.create_index(
        op.f("ix_refund_payment_id"), "refund", ["payment_id"], unique=False
    )
    create_agent_login()


def downgrade() -> None:
    op.drop_index(op.f("ix_refund_payment_id"), table_name="refund")
    op.drop_index(op.f("ix_refund_bank_reference"), table_name="refund")
    op.drop_table("refund")
    op.drop_index(op.f("ix_invoice_payment_id"), table_name="invoice")
    op.drop_index(op.f("ix_invoice_order_id"), table_name="invoice")
    op.drop_table("invoice")
    op.drop_index(op.f("ix_courier_event_shipment_id"), table_name="courier_event")
    op.drop_table("courier_event")
    op.drop_index(op.f("ix_authorisation_payment_id"), table_name="authorisation")
    op.drop_index(op.f("ix_authorisation_device_id"), table_name="authorisation")
    op.drop_table("authorisation")
    op.drop_index(op.f("ix_shipment_tracking_number"), table_name="shipment")
    op.drop_index(op.f("ix_shipment_order_id"), table_name="shipment")
    op.drop_table("shipment")
    op.drop_index(op.f("ix_payment_order_id"), table_name="payment")
    op.drop_index(op.f("ix_payment_customer_id"), table_name="payment")
    op.drop_table("payment")
    op.drop_index(op.f("ix_chat_message_order_id"), table_name="chat_message")
    op.drop_table("chat_message")
    op.drop_index(op.f("ix_customer_order_customer_id"), table_name="customer_order")
    op.drop_table("customer_order")
    op.drop_table("dispute_answer", schema="answers")
    op.drop_table("store_policy")
    op.drop_index(op.f("ix_statement_line_bank_reference"), table_name="statement_line")
    op.drop_table("statement_line")
    op.drop_index(op.f("ix_dispute_payment_id"), table_name="dispute")
    op.drop_table("dispute")
    op.drop_table("customer")
    op.execute("DROP SCHEMA answers")
