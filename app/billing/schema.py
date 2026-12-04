"""Billing tables shared by SQLite bootstrap and PostgreSQL migrations."""
from sqlalchemy import (
    BigInteger, Boolean, CheckConstraint, Column, ForeignKeyConstraint, Index, MetaData,
    String, Table, Text, UniqueConstraint, false,
)
from sqlalchemy.dialects.sqlite import dialect as sqlite_dialect
from sqlalchemy.schema import CreateIndex, CreateTable
from sqlalchemy.sql.elements import conv


metadata = MetaData(naming_convention={
    "pk": "pk_%(table_name)s",
    "uq": "uq_%(table_name)s_%(column_0_name)s",
})

orders = Table(
    "case_entitlement_orders", metadata,
    Column("order_id", String(36), primary_key=True),
    Column("owner_id", String(36), nullable=False),
    Column("session_id", String(36), nullable=False),
    Column("sku_code", String(64), nullable=False, server_default="case_pro_pass"),
    Column("amount_fen", BigInteger, nullable=False),
    Column("currency", String(3), nullable=False, server_default="CNY"),
    Column("status", String(16), nullable=False, server_default="pending"),
    Column("idempotency_key", String(128), nullable=False),
    Column("provider_channel", String(64)),
    Column("provider_trade_no", String(128)),
    Column("material_snapshot_fingerprint", String(64)),
    Column("created_at", String(32), nullable=False),
    Column("paid_at", String(32)),
    Column("refunded_at", String(32)),
    Column("updated_at", String(32), nullable=False),
    CheckConstraint("amount_fen > 0 AND amount_fen = CAST(amount_fen AS BIGINT)", name="ck_case_order_amount"),
    CheckConstraint("currency = 'CNY'", name="ck_case_order_currency"),
    CheckConstraint("status IN ('pending', 'paid', 'refunded', 'closed')", name="ck_case_order_status"),
    CheckConstraint(
        "(status IN ('pending', 'closed') AND paid_at IS NULL AND refunded_at IS NULL AND provider_trade_no IS NULL) OR "
        "(status IN ('paid', 'refunded') AND paid_at IS NOT NULL AND provider_channel IS NOT NULL "
        "AND provider_trade_no IS NOT NULL AND ((status = 'refunded') = (refunded_at IS NOT NULL)))",
        name="ck_case_order_payment_state",
    ),
    UniqueConstraint("owner_id", "idempotency_key", name="uq_case_order_owner_idempotency"),
    UniqueConstraint("order_id", "owner_id", "session_id", name="uq_case_order_scope"),
    Index("uq_case_order_provider_trade_no", "provider_trade_no", unique=True),
    Index("ix_case_order_owner_session", "owner_id", "session_id"),
)

entitlements = Table(
    "case_entitlements", metadata,
    Column("entitlement_id", String(36), primary_key=True),
    Column("owner_id", String(36), nullable=False),
    Column("session_id", String(36), nullable=False),
    Column("order_id", String(36), nullable=False, unique=True),
    Column("sku_code", String(64), nullable=False),
    Column("status", String(16), nullable=False),
    Column("material_snapshot_fingerprint", String(64)),
    Column("granted_at", String(32), nullable=False),
    Column("revoked_at", String(32)),
    CheckConstraint(
        "(status = 'active' AND revoked_at IS NULL) OR (status = 'revoked' AND revoked_at IS NOT NULL)",
        name="ck_case_entitlement_state",
    ),
    ForeignKeyConstraint(
        ["order_id", "owner_id", "session_id"],
        ["case_entitlement_orders.order_id", "case_entitlement_orders.owner_id", "case_entitlement_orders.session_id"],
        name="fk_case_entitlement_order_scope",
    ),
)

ledger = Table(
    "case_billing_ledger", metadata,
    Column("entry_id", String(36), primary_key=True),
    Column("order_id", String(36), nullable=False),
    Column("owner_id", String(36), nullable=False),
    Column("session_id", String(36), nullable=False),
    Column("entry_type", String(20), nullable=False),
    Column("amount_fen", BigInteger, nullable=False),
    Column("currency", String(3), nullable=False),
    Column("provider_channel", String(64), nullable=False),
    Column("provider_trade_no", String(128), nullable=False),
    Column("idempotency_key", String(136), nullable=False),
    Column("recorded_day", String(10), nullable=False),
    Column("created_at", String(32), nullable=False),
    CheckConstraint(
        "amount_fen = CAST(amount_fen AS BIGINT) AND ((entry_type = 'payment_captured' AND amount_fen > 0) "
        "OR (entry_type = 'refund_issued' AND amount_fen < 0))",
        name="ck_case_ledger_amount_direction",
    ),
    CheckConstraint("recorded_day = substr(created_at, 1, 10)", name="ck_case_ledger_recorded_day"),
    CheckConstraint("currency = 'CNY'", name="ck_case_ledger_currency"),
    UniqueConstraint("idempotency_key", name="uq_case_ledger_idempotency"),
    UniqueConstraint("order_id", "entry_type", name="uq_case_ledger_order_entry_type"),
    ForeignKeyConstraint(
        ["order_id", "owner_id", "session_id"],
        ["case_entitlement_orders.order_id", "case_entitlement_orders.owner_id", "case_entitlement_orders.session_id"],
        name="fk_case_ledger_order_scope",
    ),
    Index("ix_case_ledger_recorded_day", "recorded_day"),
)

# SQLite does not enforce VARCHAR lengths. Make the string limits explicit in both dialects.
for table in metadata.tables.values():
    for column in table.columns:
        if isinstance(column.type, String):
            table.append_constraint(CheckConstraint(
                f"length({column.name}) BETWEEN 1 AND {column.type.length}",
                name=f"ck_{table.name}_{column.name}_length",
            ))
    for constraint in table.constraints:
        if isinstance(constraint, CheckConstraint):
            # These names are final when copied into the application's metadata.
            constraint.name = conv(constraint.name)


# Revision 0014 uses the original tables. Keep its metadata independent of
# additions made by later migrations.
initial_metadata = metadata
metadata = MetaData(naming_convention=initial_metadata.naming_convention)
for table in initial_metadata.sorted_tables:
    table.to_metadata(metadata)
orders = metadata.tables["case_entitlement_orders"]
orders.append_column(Column("checkout_code_url", Text))
orders.append_column(Column("checkout_code_expires_at", String(32)))
orders.append_column(Column("payment_reconciliation", String(8)))
orders.append_column(Column("close_required", Boolean, nullable=False, server_default=false()))
orders.append_column(Column("payment_evidence", Text))

checkout_keys = Table(
    "case_checkout_keys", metadata,
    Column("owner_id", String(36), primary_key=True),
    Column("idempotency_key", String(128), primary_key=True),
    Column("order_id", String(36), nullable=False),
    Column("session_id", String(36), nullable=False),
    Column("material_snapshot_fingerprint", String(64)),
    ForeignKeyConstraint(
        ["order_id", "owner_id", "session_id"],
        ["case_entitlement_orders.order_id", "case_entitlement_orders.owner_id", "case_entitlement_orders.session_id"],
        name="fk_case_checkout_key_order_scope",
    ),
)


def sqlite_schema() -> str:
    dialect = sqlite_dialect()
    ddl = []
    for table in metadata.sorted_tables:
        ddl.append(str(CreateTable(table, if_not_exists=True).compile(dialect=dialect)))
        for index in sorted(table.indexes, key=lambda index: index.name):
            ddl.append(str(CreateIndex(index, if_not_exists=True).compile(dialect=dialect)))
    for operation in ("UPDATE", "DELETE"):
        ddl.append(f"""
            CREATE TRIGGER IF NOT EXISTS case_ledger_no_{operation.lower()}
            BEFORE {operation} ON case_billing_ledger
            BEGIN SELECT RAISE(ABORT, 'case billing ledger is append-only'); END
        """)
    # SQLite REPLACE can remove the existing row without firing DELETE triggers.
    ddl.append("""
        CREATE TRIGGER IF NOT EXISTS case_ledger_no_replace BEFORE INSERT ON case_billing_ledger
        WHEN EXISTS (SELECT 1 FROM case_billing_ledger WHERE entry_id = NEW.entry_id
            OR idempotency_key = NEW.idempotency_key OR (order_id = NEW.order_id AND entry_type = NEW.entry_type))
        BEGIN SELECT RAISE(ABORT, 'case billing ledger entry already exists'); END
    """)
    return ";\n".join(ddl) + ";"


BACKFILL_CHECKOUT_KEYS = """
    INSERT INTO case_checkout_keys (owner_id, idempotency_key, order_id, session_id, material_snapshot_fingerprint)
    SELECT owner_id, idempotency_key, order_id, session_id, material_snapshot_fingerprint
    FROM case_entitlement_orders WHERE 1 = 1
    ON CONFLICT (owner_id, idempotency_key) DO NOTHING
"""


def upgrade_sqlite_checkout(connection) -> None:
    connection.execute("ALTER TABLE case_entitlement_orders ADD COLUMN checkout_code_url TEXT")
    connection.execute("ALTER TABLE case_entitlement_orders ADD COLUMN checkout_code_expires_at VARCHAR(32)")
    connection.execute(str(CreateTable(checkout_keys).compile(dialect=sqlite_dialect())))
    connection.execute(BACKFILL_CHECKOUT_KEYS)


BACKFILL_CLOSING_ORDERS = """
    UPDATE case_entitlement_orders AS pending
    SET payment_reconciliation = 'closing', checkout_code_url = NULL, checkout_code_expires_at = NULL
    WHERE pending.status = 'pending' AND pending.provider_channel IS NOT NULL
        AND EXISTS (
            SELECT 1 FROM case_entitlement_orders paid
            WHERE paid.owner_id = pending.owner_id AND paid.session_id = pending.session_id
                AND paid.sku_code = pending.sku_code AND paid.status IN ('paid', 'refunded')
                AND pending.created_at <= paid.paid_at
        )
"""


def upgrade_sqlite_reconciliation(connection) -> None:
    connection.execute("ALTER TABLE case_entitlement_orders ADD COLUMN payment_reconciliation VARCHAR(8)")
    connection.execute(BACKFILL_CLOSING_ORDERS)


SPLIT_CHECKOUT_RECONCILIATION = """
    UPDATE case_entitlement_orders AS old
    SET close_required = TRUE, checkout_code_url = NULL, checkout_code_expires_at = NULL
    WHERE old.status = 'pending' AND (
        old.payment_reconciliation = 'closing' OR (
            old.payment_reconciliation = 'review' AND EXISTS (
                SELECT 1 FROM case_entitlement_orders paid
                JOIN case_entitlements e ON e.order_id = paid.order_id
                WHERE paid.owner_id = old.owner_id AND paid.session_id = old.session_id
                    AND paid.sku_code = old.sku_code AND old.created_at <= paid.paid_at
                    AND paid.status IN ('paid', 'refunded')
                    AND (e.revoked_at IS NULL OR e.revoked_at <> e.granted_at)
            )
        )
    )
"""

PRESERVE_PRIOR_REVIEW = """
    UPDATE case_entitlement_orders SET
        payment_evidence = CASE WHEN payment_reconciliation = 'review' AND provider_channel = 'alipay'
                                THEN '{"prior_review": true}' ELSE NULL END,
        payment_reconciliation = CASE WHEN payment_reconciliation = 'closing' THEN NULL ELSE payment_reconciliation END
    WHERE payment_reconciliation IS NOT NULL
"""


def upgrade_sqlite_checkout_evidence(connection) -> None:
    connection.execute("ALTER TABLE case_entitlement_orders ADD COLUMN close_required BOOLEAN NOT NULL DEFAULT FALSE")
    connection.execute("ALTER TABLE case_entitlement_orders ADD COLUMN payment_evidence TEXT")
    connection.execute(SPLIT_CHECKOUT_RECONCILIATION)
    connection.execute(PRESERVE_PRIOR_REVIEW)
