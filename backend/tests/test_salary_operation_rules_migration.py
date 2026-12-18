"""The P5 rule-draft migration is additive and refuses to discard rule history."""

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
    path = Path(__file__).parents[1] / "alembic" / "versions" / "salary_operation_rules_01.py"
    spec = importlib.util.spec_from_file_location("salary_operation_rules_01", path)
    migration = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    spec.loader.exec_module(migration)
    return migration


def test_salary_operation_rule_migration_is_additive_and_preserves_review_rows():
    url = os.environ["EXPENDITURE_TEST_URL"].replace("postgresql+asyncpg://", "postgresql+psycopg2://")
    engine = sa.create_engine(url)
    schema = "salary_operation_migration_" + uuid4().hex
    migration = _load_migration()
    try:
        with engine.begin() as conn:
            conn.execute(sa.text(f'CREATE SCHEMA "{schema}"'))
            conn.execute(sa.text(f'SET LOCAL search_path TO "{schema}"'))
            conn.execute(sa.text("CREATE TABLE users (id UUID PRIMARY KEY)"))
            with Operations.context(MigrationContext.configure(conn)):
                migration.upgrade()
            assert sa.inspect(conn).has_table("salary_operation_rules")
            user_id, rule_id = uuid4(), uuid4()
            conn.execute(sa.text("INSERT INTO users(id) VALUES (:id)"), {"id": user_id})
            conn.execute(sa.text("""INSERT INTO salary_operation_rules
                (id, rule_type, name, calculation_method, amount, effective_from, is_enabled,
                 review_status, reason, created_by)
                VALUES (:id,'dispatch_allowance','每趟出车补贴','per_trip',25,'2027-01-01',false,'approved','reviewed draft',:user)"""),
                {"id": rule_id, "user": user_id})
            with Operations.context(MigrationContext.configure(conn)):
                with pytest.raises(RuntimeError, match="复核记录"):
                    migration.downgrade()
            conn.execute(sa.text("DELETE FROM salary_operation_rules WHERE id=:id"), {"id": rule_id})
            with Operations.context(MigrationContext.configure(conn)):
                migration.downgrade()
            assert not sa.inspect(conn).has_table("salary_operation_rules")
    finally:
        with engine.begin() as conn:
            conn.execute(sa.text(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE'))
        engine.dispose()
