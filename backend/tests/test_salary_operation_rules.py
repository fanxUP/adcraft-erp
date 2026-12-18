"""Operational pay rules are reviewable drafts and have no automatic payroll effect."""

import os
from datetime import date
from decimal import Decimal
from uuid import uuid4

import pytest
import pytest_asyncio
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

import app.main  # noqa: F401 - register complete model graph
from app.models.base import Base
from app.models.salary_operation_rule import SalaryOperationRule
from app.models.user import User
from app.services.salary_operation_rules import SalaryOperationRuleService


pytestmark = pytest.mark.asyncio


@pytest_asyncio.fixture
async def rules_db():
    url = os.getenv("EXPENDITURE_TEST_URL")
    if not url:
        if os.getenv("CI_REQUIRE_DATABASE_TESTS") == "1":
            pytest.fail("missing isolated PostgreSQL test URL")
        pytest.skip("requires explicitly isolated PostgreSQL")
    schema = "salary_operation_" + uuid4().hex
    engine = create_async_engine(url, connect_args={"server_settings": {"search_path": schema}})
    try:
        async with engine.begin() as conn:
            await conn.execute(text(f'CREATE SCHEMA "{schema}"'))
            await conn.run_sync(Base.metadata.create_all)
        async with AsyncSession(engine, expire_on_commit=False) as db:
            author = User(username="operation-author-" + uuid4().hex, password_hash="test-hash")
            reviewer = User(username="operation-reviewer-" + uuid4().hex, password_hash="test-hash")
            db.add_all([author, reviewer])
            await db.commit()
            ids = {"author": author.id, "reviewer": reviewer.id}
        yield engine, ids
    finally:
        async with engine.begin() as conn:
            await conn.execute(text(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE'))
        await engine.dispose()


async def test_rule_requires_separate_review_and_stays_disabled_after_approval(rules_db):
    engine, ids = rules_db
    async with AsyncSession(engine, expire_on_commit=False) as db, db.begin():
        service = SalaryOperationRuleService(db)
        created = await service.create({
            "rule_type": "dispatch_allowance",
            "name": "每趟出车补贴",
            "calculation_method": "per_trip",
            "amount": Decimal("25.00"),
            "rate": None,
            "monthly_cap": Decimal("500.00"),
            "effective_from": date(2027, 1, 1),
            "effective_to": None,
            "reason": "新财年拟议政策，待人事与财务确认",
        }, ids["author"])
        rule_id = created["id"]
        assert created["review_status"] == "draft"
        assert created["is_enabled"] is False
        assert created["payroll_effect"] is False
        submitted = await service.submit(rule_id)
        assert submitted["review_status"] == "pending_review"
        with pytest.raises(ValueError, match="不能复核自己的"):
            await service.review(rule_id, ids["author"], "approved", "自我复核")
        approved = await service.review(rule_id, ids["reviewer"], "approved", "核对政策草案")
        assert approved["review_status"] == "approved"
        assert approved["is_enabled"] is False
        assert approved["payroll_effect"] is False
        persisted = await db.scalar(select(SalaryOperationRule).where(SalaryOperationRule.id == rule_id))
        assert persisted.amount == Decimal("25.00")
        assert persisted.is_enabled is False


async def test_rejected_rule_can_be_corrected_and_resubmitted(rules_db):
    engine, ids = rules_db
    async with AsyncSession(engine, expire_on_commit=False) as db, db.begin():
        service = SalaryOperationRuleService(db)
        created = await service.create({
            "rule_type": "aerial_allowance", "name": "高空作业补贴",
            "calculation_method": "fixed", "amount": Decimal("60.00"), "rate": None,
            "monthly_cap": None, "effective_from": date(2027, 1, 1), "effective_to": None,
            "reason": "草拟补贴金额",
        }, ids["author"])
        await service.submit(created["id"])
        rejected = await service.review(created["id"], ids["reviewer"], "rejected", "缺少适用条件")
        assert rejected["review_status"] == "rejected"
        corrected = await service.update(created["id"], {
            "rule_type": "aerial_allowance", "name": "高空作业补贴",
            "calculation_method": "fixed", "amount": Decimal("80.00"), "rate": None,
            "monthly_cap": None, "effective_from": date(2027, 1, 1), "effective_to": None,
            "reason": "按确认的岗位范围更新草案",
        })
        assert corrected["review_status"] == "draft"
        assert corrected["is_enabled"] is False
        assert corrected["amount"] == Decimal("80.00")
