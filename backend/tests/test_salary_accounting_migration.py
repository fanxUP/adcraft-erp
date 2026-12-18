"""Apply the payroll-accounting migration in an isolated PostgreSQL schema."""

import importlib.util
import os
from pathlib import Path
from uuid import uuid4

import pytest
import sqlalchemy as sa
from alembic.migration import MigrationContext
from alembic.operations import Operations


@pytest.mark.skipif(
    not os.getenv("EXPENDITURE_TEST_URL"),
    reason="requires explicitly isolated PostgreSQL",
)
def test_salary_accounting_migration_and_audit_preservation():
    url = os.environ["EXPENDITURE_TEST_URL"].replace(
        "postgresql+asyncpg://", "postgresql+psycopg2://"
    )
    engine = sa.create_engine(url)
    schema = "salary_accounting_migration_" + uuid4().hex
    path = Path(__file__).parents[1] / "alembic/versions/salary_accounting_01.py"
    spec = importlib.util.spec_from_file_location("salary_accounting_migration", path)
    migration = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(migration)
    try:
        with engine.begin() as conn:
            conn.execute(sa.text(f'CREATE SCHEMA "{schema}"'))
            conn.execute(sa.text(f'SET LOCAL search_path TO "{schema}"'))
            for table in ("users", "salary_records", "bank_ledger_entries", "vehicles", "aerial_vehicles"):
                conn.execute(sa.text(f'CREATE TABLE {table} (id uuid PRIMARY KEY)'))
            with Operations.context(MigrationContext.configure(conn)):
                migration.upgrade()

            table_names = set(sa.inspect(conn).get_table_names())
            assert {
                "salary_payment_claims",
                "salary_cost_allocation_batches",
                "salary_cost_allocations",
            }.issubset(table_names)
            claim_indexes = {
                index["name"]: index
                for index in sa.inspect(conn).get_indexes("salary_payment_claims")
            }
            assert claim_indexes["uq_salary_payment_claim_active_source"]["unique"] is True
            assert "is_voided = false" in claim_indexes[
                "uq_salary_payment_claim_active_source"
            ]["dialect_options"]["postgresql_where"]

            user_id, salary_id, entry_id = uuid4(), uuid4(), uuid4()
            conn.execute(sa.text("INSERT INTO users (id) VALUES (:id)"), {"id": user_id})
            conn.execute(sa.text("INSERT INTO salary_records (id) VALUES (:id)"), {"id": salary_id})
            conn.execute(sa.text("INSERT INTO bank_ledger_entries (id) VALUES (:id)"), {"id": entry_id})
            conn.execute(
                sa.text("""INSERT INTO salary_payment_claims
                    (id, salary_record_id, bank_ledger_entry_id, amount, source_snapshot, request_id, created_by)
                    VALUES (:id, :salary, :entry, 10, '{}'::jsonb, :request, :actor)"""),
                {"id": uuid4(), "salary": salary_id, "entry": entry_id, "request": uuid4(), "actor": user_id},
            )
            with pytest.raises(RuntimeError, match="保留工资审计数据"):
                with Operations.context(MigrationContext.configure(conn)):
                    migration.downgrade()
    finally:
        with engine.begin() as conn:
            conn.execute(sa.text(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE'))
        engine.dispose()
