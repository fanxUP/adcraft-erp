"""P6 additive schema upgrades run only in a disposable PostgreSQL schema."""

import importlib.util
import os
from pathlib import Path
from uuid import uuid4

import pytest
import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations


pytestmark = pytest.mark.skipif(not os.getenv("EXPENDITURE_TEST_URL"), reason="requires explicitly isolated PostgreSQL")


def _load_migration():
    path = Path(__file__).parents[1] / "alembic" / "versions" / "p6_business_sources_01.py"
    spec = importlib.util.spec_from_file_location("p6_business_sources_01", path)
    migration = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(migration)
    return migration


def test_p6_migration_adds_review_tables_and_protects_audit_rows():
    url = os.environ["EXPENDITURE_TEST_URL"].replace(
        "postgresql+asyncpg://", "postgresql+psycopg2://"
    )
    engine = sa.create_engine(url)
    schema = "p6_migration_" + uuid4().hex
    migration = _load_migration()
    try:
        with engine.begin() as conn:
            conn.execute(sa.text(f'CREATE SCHEMA "{schema}"'))
            conn.execute(sa.text(f'SET LOCAL search_path TO "{schema}"'))
            for ddl in (
                "CREATE TABLE users (id UUID PRIMARY KEY)",
                "CREATE TABLE employees (id UUID PRIMARY KEY)",
                "CREATE TABLE aerial_personnel (id UUID PRIMARY KEY)",
                "CREATE TABLE aerial_daily_ledgers (id UUID PRIMARY KEY)",
                "CREATE TABLE attendance_records (id UUID PRIMARY KEY)",
                "CREATE TABLE aerial_ledger_settlements (id UUID PRIMARY KEY)",
                "CREATE TABLE bank_ledger_entries (id UUID PRIMARY KEY)",
            ):
                conn.execute(sa.text(ddl))
            with Operations.context(MigrationContext.configure(conn)):
                migration.upgrade()

            columns = sa.inspect(conn).get_columns("aerial_ledger_settlements")
            assert {"is_voided", "reversed_at", "reversed_by", "reversal_reason"} <= {item["name"] for item in columns}
            for table in ("aerial_ledger_participants", "attendance_business_sources", "aerial_receipt_matches"):
                assert sa.inspect(conn).has_table(table)

            user_id, employee_id, entry_id, ledger_id, settlement_id = [uuid4() for _ in range(5)]
            conn.execute(sa.text("INSERT INTO users(id) VALUES (:id)"), {"id": user_id})
            conn.execute(sa.text("INSERT INTO employees(id) VALUES (:id)"), {"id": employee_id})
            conn.execute(sa.text("INSERT INTO bank_ledger_entries(id) VALUES (:id)"), {"id": entry_id})
            conn.execute(sa.text("INSERT INTO aerial_daily_ledgers(id) VALUES (:id)"), {"id": ledger_id})
            conn.execute(sa.text("INSERT INTO aerial_ledger_settlements(id) VALUES (:id)"), {"id": settlement_id})
            match_id, request_id = uuid4(), uuid4()
            conn.execute(
                sa.text("""INSERT INTO aerial_receipt_matches
                    (id, request_id, bank_entry_id, ledger_id, settlement_id, amount, mode, status,
                     source_snapshot, reason) VALUES
                    (:id,:request_id,:entry,:ledger,:settlement,100,'created_settlement','active','{}','check')"""),
                {"id": match_id, "request_id": request_id, "entry": entry_id, "ledger": ledger_id, "settlement": settlement_id},
            )
            with Operations.context(MigrationContext.configure(conn)):
                with pytest.raises(RuntimeError, match="aerial_receipt_matches"):
                    migration.downgrade()
            conn.execute(sa.text("DELETE FROM aerial_receipt_matches WHERE id=:id"), {"id": match_id})

            decision_id = uuid4()
            conn.execute(
                sa.text("""INSERT INTO attendance_business_sources
                    (id, employee_id, business_date, source_type, source_id, source_snapshot, status)
                    VALUES (:id,:employee,'2026-12-18','aerial_ledger_primary',:source,'{}','confirmed')"""),
                {"id": decision_id, "employee": employee_id, "source": ledger_id},
            )
            with Operations.context(MigrationContext.configure(conn)):
                with pytest.raises(RuntimeError, match="attendance_business_sources"):
                    migration.downgrade()
            conn.execute(sa.text("DELETE FROM attendance_business_sources WHERE id=:id"), {"id": decision_id})
            with Operations.context(MigrationContext.configure(conn)):
                migration.downgrade()
            assert not sa.inspect(conn).has_table("aerial_receipt_matches")
            assert "is_voided" not in {item["name"] for item in sa.inspect(conn).get_columns("aerial_ledger_settlements")}
    finally:
        with engine.begin() as conn:
            conn.execute(sa.text(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE'))
        engine.dispose()
