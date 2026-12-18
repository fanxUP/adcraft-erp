import asyncio
import importlib
import os
import pkgutil
from datetime import date
from decimal import Decimal
from uuid import uuid4

import pytest
import pytest_asyncio
import sqlalchemy as sa
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

import app.main  # noqa: F401 — register the complete model graph
import app.models
from app.models.base import Base
from app.models.bank_ledger import BankLedgerEntry
from app.models.company_account import CompanyAccount
from app.models.employee import Employee
from app.models.salary import SalaryRecord
from app.models.salary_accounting import SalaryCostAllocationBatch
from app.models.user import User
from app.models.vehicle import Vehicle
from app.services.salary_service import SalaryRecordService
from app.services.salary_accounting import (
    SalaryAccountingService,
    apportion_by_hours,
    apportion_by_percentage,
    available_salary_amount,
    validate_manual_allocations,
)


@pytest_asyncio.fixture
async def salary_context():
    url = os.getenv("EXPENDITURE_TEST_URL")
    if not url:
        if os.getenv("CI_REQUIRE_DATABASE_TESTS") == "1":
            pytest.fail("missing isolated PostgreSQL test URL")
        pytest.skip("requires explicitly isolated PostgreSQL")
    for module in pkgutil.iter_modules(app.models.__path__):
        importlib.import_module(f"app.models.{module.name}")
    schema = "salary_accounting_" + uuid4().hex
    engine = create_async_engine(
        url,
        connect_args={"server_settings": {"search_path": schema}},
    )
    try:
        async with engine.begin() as conn:
            await conn.execute(sa.text(f'CREATE SCHEMA "{schema}"'))
            await conn.run_sync(Base.metadata.create_all)
        async with AsyncSession(engine, expire_on_commit=False) as db:
            actor = User(username="salary-test-" + uuid4().hex, password_hash="test-hash")
            employee = Employee(
                employee_no="T" + uuid4().hex[:10],
                name="工资测试员工" + uuid4().hex[:6],
                employment_status="active",
                is_active=True,
            )
            account = CompanyAccount(
                name="工资测试账户" + uuid4().hex[:6],
                account_type="bank",
                is_active=True,
            )
            db.add_all([actor, employee, account])
            await db.flush()
            salary = SalaryRecord(
                employee_id=employee.id,
                month="2026-05",
                base_salary=Decimal("6500.00"),
                net_salary=Decimal("6500.00"),
                payment_status="calculated",
                snapshot={
                    "employee": {"employee_name": employee.name, "department": "测试部"},
                    "values": {"basic": 6500, "net": 6500},
                },
            )
            entry = BankLedgerEntry(
                account_id=account.id,
                entry_type="manual",
                direction="expense",
                entry_date=date(2026, 5, 26),
                amount=Decimal("3000.00"),
                counterparty_name=employee.name,
                category="工资",
                summary="已登记工资付款",
            )
            vehicle_a = Vehicle(
                vehicle_type="van",
                plate_number="TEST-" + uuid4().hex[:6],
                vehicle_name="工资分摊测试车A",
                status="available",
            )
            vehicle_b = Vehicle(
                vehicle_type="van",
                plate_number="TEST-" + uuid4().hex[:6],
                vehicle_name="工资分摊测试车B",
                status="available",
            )
            db.add_all([salary, entry, vehicle_a, vehicle_b])
            await db.flush()
            ids = {
                "actor": actor.id,
                "employee": employee.id,
                "account": account.id,
                "salary": salary.id,
                "entry": entry.id,
                "vehicle_a": vehicle_a.id,
                "vehicle_b": vehicle_b.id,
                "employee_name": employee.name,
            }
            await db.commit()
        yield engine, ids
    finally:
        async with engine.begin() as conn:
            await conn.execute(sa.text(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE'))
        await engine.dispose()


def test_percentage_allocation_splits_eight_thousand_exactly():
    assert apportion_by_percentage(Decimal("8000.00"), [60, 20, 20]) == [
        Decimal("4800.00"),
        Decimal("1600.00"),
        Decimal("1600.00"),
    ]


def test_percentage_allocation_assigns_rounding_tail_to_last_target():
    assert apportion_by_percentage(Decimal("100.00"), [33.3333, 33.3333, 33.3334]) == [
        Decimal("33.33"),
        Decimal("33.33"),
        Decimal("33.34"),
    ]


def test_percentage_allocation_cannot_exceed_one_hundred_percent():
    with pytest.raises(ValueError, match="100%"):
        apportion_by_percentage(Decimal("100"), [60, 50])


def test_hours_allocation_is_proportional_and_keeps_cents():
    assert apportion_by_hours(Decimal("100.00"), [2, 1]) == [
        Decimal("66.66"),
        Decimal("33.34"),
    ]


def test_hours_allocation_requires_positive_hours():
    with pytest.raises(ValueError, match="工时"):
        apportion_by_hours(Decimal("100"), [0, 0])


def test_manual_allocations_cannot_exceed_component_amount():
    assert validate_manual_allocations(Decimal("6500"), [3000, 3500]) == [
        Decimal("3000.00"),
        Decimal("3500.00"),
    ]
    with pytest.raises(ValueError, match="超过"):
        validate_manual_allocations(Decimal("6500"), [3000, 3500.01])


def test_historical_claim_reduces_new_payable_balance():
    assert available_salary_amount(
        Decimal("6500"), Decimal("3000"), Decimal("0")
    ) == Decimal("3500.00")
    assert available_salary_amount(
        Decimal("6500"), Decimal("3000"), Decimal("2000")
    ) == Decimal("1500.00")


def test_salary_balance_rejects_overlapping_payments():
    with pytest.raises(ValueError, match="超过工资可付余额"):
        available_salary_amount(
            Decimal("6500"), Decimal("4000"), Decimal("3000")
        )


@pytest.mark.asyncio
async def test_history_claim_then_new_payment_and_void_preserve_cash_facts(salary_context):
    engine, ids = salary_context
    async with AsyncSession(engine, expire_on_commit=False) as db:
        accounting = SalaryAccountingService(db)
        preview = await accounting.preview_claim(ids["salary"], ids["entry"], Decimal("3000"))
        assert preview["salary_available_after"] == 3500
        assert preview["bank_entry_available_after"] == 0
        claim = await accounting.create_claim(
            ids["salary"], ids["entry"], Decimal("3000"), uuid4(), ids["actor"]
        )
        summary = await accounting.payment_summary(
            await db.get(SalaryRecord, ids["salary"])
        )
        assert summary["paid_amount"] == Decimal("3000.00")
        assert summary["remaining_amount"] == Decimal("3500.00")
        assert summary["status"] == "partial"
        assert await db.scalar(sa.select(sa.func.count()).select_from(BankLedgerEntry)) == 1

        payment = await SalaryRecordService(db).register_payment(
            "2026-05",
            ids["employee"],
            {
                "idempotency_key": uuid4(),
                "amount": Decimal("3500.00"),
                "paid_at": "2026-06-02",
                "payment_account_id": ids["account"],
                "payment_method": "转账支付",
                "remark": "认领余额后的新付款",
            },
            ids["actor"],
        )
        assert payment["paid_amount"] == 3500
        salary = await db.get(SalaryRecord, ids["salary"])
        summary = await accounting.payment_summary(salary)
        assert summary["paid_amount"] == Decimal("6500.00")
        assert summary["remaining_amount"] == Decimal("0.00")
        assert summary["status"] == "paid"
        assert await db.scalar(sa.select(sa.func.count()).select_from(BankLedgerEntry)) == 1
        may_payments = await accounting.payment_month_report("2026-05")
        june_payments = await accounting.payment_month_report("2026-06")
        assert may_payments["total_amount"] == 3000
        assert may_payments["rows"][0]["cost_month"] == "2026-05"
        assert may_payments["rows"][0]["payment_kind"] == "认领已有付款"
        assert june_payments["total_amount"] == 3500
        assert june_payments["rows"][0]["cost_month"] == "2026-05"
        assert june_payments["rows"][0]["payment_kind"] == "新增工资付款"

        await accounting.void_claim(claim["id"], uuid4(), "付款记录重复，撤销认领", ids["actor"])
        summary = await accounting.payment_summary(salary)
        assert summary["paid_amount"] == Decimal("3500.00")
        assert summary["remaining_amount"] == Decimal("3000.00")
        assert await db.scalar(sa.select(sa.func.count()).select_from(BankLedgerEntry)) == 1
        history = await accounting.payment_history(ids["salary"])
        assert {item["status"] for item in history["payments"]} == {"active", "voided"}
        assert (await accounting.payment_month_report("2026-05"))["total_amount"] == 0


@pytest.mark.asyncio
async def test_cost_allocation_versions_split_eight_thousand_without_loss(salary_context):
    engine, ids = salary_context
    async with AsyncSession(engine, expire_on_commit=False) as db:
        salary = await db.get(SalaryRecord, ids["salary"])
        salary.base_salary = Decimal("8000.00")
        salary.net_salary = Decimal("8000.00")
        salary.snapshot = {**salary.snapshot, "values": {"basic": 8000, "net": 8000}}
        await db.flush()
        service = SalaryAccountingService(db)
        result = await service.save_allocations(
            ids["salary"],
            {
                "reason": "按本月车辆使用情况分摊",
                "allocations": [
                    {"component_key": "net_salary", "target_type": "vehicle", "vehicle_id": ids["vehicle_a"], "allocation_method": "percentage", "weight": Decimal("60")},
                    {"component_key": "net_salary", "target_type": "vehicle", "vehicle_id": ids["vehicle_b"], "allocation_method": "percentage", "weight": Decimal("20")},
                    {"component_key": "net_salary", "target_type": "department", "department": "测试部", "allocation_method": "percentage", "weight": Decimal("20")},
                ],
            },
            ids["actor"],
        )
        assert result["version"] == 1
        assert [row["amount"] for row in result["allocations"]] == [4800, 1600, 1600]
        assert sum(row["amount"] for row in result["allocations"]) == 8000

        revised = await service.save_allocations(
            ids["salary"],
            {
                "reason": "复核后更新分摊比例",
                "allocations": [
                    {"component_key": "net_salary", "target_type": "vehicle", "vehicle_id": ids["vehicle_a"], "allocation_method": "percentage", "weight": Decimal("50")},
                    {"component_key": "net_salary", "target_type": "vehicle", "vehicle_id": ids["vehicle_b"], "allocation_method": "percentage", "weight": Decimal("25")},
                    {"component_key": "net_salary", "target_type": "department", "department": "测试部", "allocation_method": "percentage", "weight": Decimal("25")},
                ],
            },
            ids["actor"],
        )
        assert revised["version"] == 2
        assert [row["amount"] for row in revised["allocations"]] == [4000, 2000, 2000]
        assert await db.scalar(sa.select(sa.func.count()).select_from(SalaryCostAllocationBatch)) == 2


@pytest.mark.asyncio
async def test_concurrent_claims_cannot_exceed_salary_or_bank_entry(salary_context):
    engine, ids = salary_context
    barrier = asyncio.Barrier(2)

    async def claim_once():
        async with AsyncSession(engine, expire_on_commit=False) as db:
            async with db.begin():
                await barrier.wait()
                return await SalaryAccountingService(db).create_claim(
                    ids["salary"], ids["entry"], Decimal("2000"), uuid4(), ids["actor"]
                )

    results = await asyncio.gather(claim_once(), claim_once(), return_exceptions=True)
    assert sum(isinstance(result, dict) for result in results) == 1
    assert sum(isinstance(result, ValueError) for result in results) == 1
