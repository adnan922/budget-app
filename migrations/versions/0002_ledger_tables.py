"""ledger_tables: accounts, categories, append-only transactions + immutability trigger

Revision ID: 0002_ledger_tables
Revises: 0001_platform_init
Create Date: 2026-12-22 00:01:00+00:00
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0002_ledger_tables"
down_revision: str | None = "0001_platform_init"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "ledger_accounts",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("name", sa.String(length=100), nullable=False),
        sa.Column("type", sa.String(length=20), nullable=False),
        sa.Column("archived", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column("idempotency_key", sa.String(length=200), nullable=True),
        sa.Column("request_hash", sa.String(length=64), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("type IN ('cash', 'bank', 'wallet')", name="ck_ledger_accounts_type_valid"),
        sa.PrimaryKeyConstraint("id", name="pk_ledger_accounts"),
        sa.UniqueConstraint("user_id", "name", name="uq_ledger_accounts_user_name"),
    )
    op.create_index("ix_ledger_accounts_user_id", "ledger_accounts", ["user_id"])
    op.create_index(
        "uq_ledger_accounts_user_idempotency_key",
        "ledger_accounts",
        ["user_id", "idempotency_key"],
        unique=True,
        postgresql_where=sa.text("idempotency_key IS NOT NULL"),
    )

    op.create_table(
        "ledger_categories",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("name", sa.String(length=100), nullable=False),
        sa.Column("kind", sa.String(length=20), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.CheckConstraint("kind IN ('expense', 'income')", name="ck_ledger_categories_kind_valid"),
        sa.PrimaryKeyConstraint("id", name="pk_ledger_categories"),
        sa.UniqueConstraint("user_id", "name", "kind", name="uq_ledger_categories_user_name_kind"),
    )
    op.create_index("ix_ledger_categories_user_id", "ledger_categories", ["user_id"])

    op.create_table(
        "ledger_transactions",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("account_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("category_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("direction", sa.String(length=3), nullable=False),
        sa.Column("amount_paise", sa.BigInteger(), nullable=False),
        sa.Column("source", sa.String(length=20), nullable=False),
        sa.Column("reverses_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("transfer_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("occurred_on", sa.Date(), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("note_enc", sa.LargeBinary(), nullable=True),
        sa.Column("payee_enc", sa.LargeBinary(), nullable=True),
        sa.Column("idempotency_key", sa.String(length=200), nullable=False),
        sa.Column("request_hash", sa.String(length=64), nullable=False),
        sa.CheckConstraint("direction IN ('in', 'out')", name="ck_ledger_transactions_direction_valid"),
        sa.CheckConstraint("amount_paise > 0", name="ck_ledger_transactions_amount_positive"),
        sa.CheckConstraint(
            "source IN ('manual', 'recurring', 'reversal', 'transfer', 'opening')",
            name="ck_ledger_transactions_source_valid",
        ),
        sa.ForeignKeyConstraint(
            ["account_id"],
            ["ledger_accounts.id"],
            name="fk_ledger_transactions_account_id_ledger_accounts",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["category_id"],
            ["ledger_categories.id"],
            name="fk_ledger_transactions_category_id_ledger_categories",
            ondelete="RESTRICT",
        ),
        sa.ForeignKeyConstraint(
            ["reverses_id"],
            ["ledger_transactions.id"],
            name="fk_ledger_transactions_reverses_id_ledger_transactions",
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name="pk_ledger_transactions"),
        sa.UniqueConstraint("user_id", "idempotency_key", name="uq_ledger_transactions_user_idemp"),
    )
    op.create_index("ix_ledger_transactions_user_id", "ledger_transactions", ["user_id"])
    op.create_index("ix_ledger_transactions_transfer_id", "ledger_transactions", ["transfer_id"])
    op.create_index(
        "uq_ledger_transactions_user_reverses_id",
        "ledger_transactions",
        ["user_id", "reverses_id"],
        unique=True,
        postgresql_where=sa.text("reverses_id IS NOT NULL"),
    )
    op.create_index(
        "ix_ledger_transactions_user_history",
        "ledger_transactions",
        ["user_id", sa.text("occurred_on DESC"), sa.text("created_at DESC"), sa.text("id DESC")],
    )
    op.create_index(
        "ix_ledger_transactions_user_account_date",
        "ledger_transactions",
        ["user_id", "account_id", "occurred_on"],
    )

    # Append-only immutability trigger (PRD G1 / FR-14)
    op.execute(
        """
        CREATE OR REPLACE FUNCTION prevent_ledger_transaction_mutation()
        RETURNS trigger AS $$
        BEGIN
            RAISE EXCEPTION 'ledger_transactions is append-only; use a reversal entry instead';
        END;
        $$ LANGUAGE plpgsql;
        """
    )
    op.execute(
        """
        CREATE TRIGGER trg_ledger_transactions_immutable
        BEFORE UPDATE OR DELETE ON ledger_transactions
        FOR EACH ROW EXECUTE FUNCTION prevent_ledger_transaction_mutation();
        """
    )


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS trg_ledger_transactions_immutable ON ledger_transactions;")
    op.execute("DROP FUNCTION IF EXISTS prevent_ledger_transaction_mutation();")
    op.drop_table("ledger_transactions")
    op.drop_table("ledger_categories")
    op.drop_table("ledger_accounts")
