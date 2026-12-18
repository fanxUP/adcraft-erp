"""Partial-refund audit schema uses disposable PostgreSQL schemas."""

import importlib.util
import os
from pathlib import Path
from uuid import uuid4

import pytest
import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations

pytestmark = pytest.mark.skipif(
    not os.getenv("EXPENDITURE_TEST_URL"), reason="requires explicitly isolated PostgreSQL"
)


def _load_migration():
    path = Path(__file__).parents[1] / "alembic" / "versions" / "aerial_receipt_refunds_01.py"
    spec = importlib.util.spec_from_file_location("aerial_receipt_refunds_01", path)
    migration = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(migration)
    return migration


def test_refund_migration_preserves_audit_rows():
    url = os.environ["EXPENDITURE_TEST_URL"].replace(
        "postgresql+asyncpg://", "postgresql+psycopg2://"
    )
    engine = sa.create_engine(url)
    schema = "aerial_refund_migration_" + uuid4().hex
    migration = _load_migration()
    try:
        with engine.begin() as conn:
            conn.execute(sa.text(f'CREATE SCHEMA "{schema}"'))
            conn.execute(sa.text(f'SET LOCAL search_path TO "{schema}"'))
            for table in (
                "CREATE TABLE users (id UUID PRIMARY KEY)",
                "CREATE TABLE bank_ledger_entries (id UUID PRIMARY KEY)",
                "CREATE TABLE aerial_receipt_matches (id UUID PRIMARY KEY)",
                "CREATE TABLE aerial_ledger_settlements (id UUID PRIMARY KEY)",
                "CREATE TABLE aerial_daily_ledgers (id UUID PRIMARY KEY)",
            ):
                conn.execute(sa.text(table))
            with Operations.context(MigrationContext.configure(conn)):
                migration.upgrade()
            assert sa.inspect(conn).has_table("aerial_receipt_refunds")
            actor, bank, match, settlement, ledger, refund = [uuid4() for _ in range(6)]
            for table, value in (
                ("users", actor),
                ("bank_ledger_entries", bank),
                ("aerial_receipt_matches", match),
                ("aerial_ledger_settlements", settlement),
                ("aerial_daily_ledgers", ledger),
            ):
                conn.execute(sa.text(f"INSERT INTO {table}(id) VALUES (:id)"), {"id": value})
            conn.execute(
                sa.text("""INSERT INTO aerial_receipt_refunds
                    (id, request_id, refund_entry_id, receipt_match_id, settlement_id,
                     ledger_id, amount, source_snapshot, reason, created_by)
                    VALUES (:id, :request, :bank, :match, :settlement, :ledger,
                            10, '{}'::jsonb, 'partial refund', :actor)"""),
                {
                    "id": refund,
                    "request": uuid4(),
                    "bank": bank,
                    "match": match,
                    "settlement": settlement,
                    "ledger": ledger,
                    "actor": actor,
                },
            )
            with Operations.context(MigrationContext.configure(conn)):
                with pytest.raises(RuntimeError, match="保留高空作业收款退款审计"):
                    migration.downgrade()
            conn.execute(sa.text("DELETE FROM aerial_receipt_refunds WHERE id=:id"), {"id": refund})
            with Operations.context(MigrationContext.configure(conn)):
                migration.downgrade()
            assert not sa.inspect(conn).has_table("aerial_receipt_refunds")
    finally:
        with engine.begin() as conn:
            conn.execute(sa.text(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE'))
        engine.dispose()
