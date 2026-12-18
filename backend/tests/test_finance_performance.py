"""Performance totals are aggregated per source before joining vehicle facts."""

import os
from datetime import date, datetime
from decimal import Decimal
from uuid import uuid4

import pytest
import pytest_asyncio
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

import app.main  # noqa: F401 - register complete model graph
from app.models.aerial import AerialDailyLedger, AerialLedgerParticipant, AerialPersonnel, AerialVehicle, AerialVehicleCost
from app.models.bank_ledger import BankLedgerEntry
from app.models.base import Base
from app.models.company_account import CompanyAccount
from app.models.employee import Employee
from app.models.salary import SalaryRecord
from app.models.salary_accounting import SalaryCostAllocation, SalaryCostAllocationBatch
from app.models.vehicle import Vehicle, VehicleFuelRecord, VehicleMaintenanceRecord
from app.models.vehicle_finance import allocations as FinanceAllocations
from app.services.finance_performance import FinancePerformanceService


pytestmark = pytest.mark.asyncio


@pytest_asyncio.fixture
async def performance_db():
    url = os.getenv("EXPENDITURE_TEST_URL")
    if not url:
        if os.getenv("CI_REQUIRE_DATABASE_TESTS") == "1":
            pytest.fail("missing isolated PostgreSQL test URL")
        pytest.skip("requires explicitly isolated PostgreSQL")
    schema = "performance_" + uuid4().hex
    engine = create_async_engine(url, connect_args={"server_settings": {"search_path": schema}})
    try:
        async with engine.begin() as conn:
            await conn.execute(text(f'CREATE SCHEMA "{schema}"'))
            await conn.run_sync(Base.metadata.create_all)
        async with AsyncSession(engine, expire_on_commit=False) as db:
            ordinary = Vehicle(plate_number="PF" + uuid4().hex[:6], vehicle_name="报表普通车", vehicle_type="van")
            aerial = AerialVehicle(plate_number="PA" + uuid4().hex[:6], vehicle_name="报表高空车")
            account = CompanyAccount(name="报表账户" + uuid4().hex[:8], account_type="bank")
            employee_1 = Employee(employee_no="PF-" + uuid4().hex[:8], name="司机甲", employment_status="active")
            employee_2 = Employee(employee_no="PF-" + uuid4().hex[:8], name="助手乙", employment_status="active")
            db.add_all([ordinary, aerial, account, employee_1, employee_2])
            await db.flush()
            db.add_all([
                VehicleFuelRecord(vehicle_id=ordinary.id, fuel_time=datetime(2026, 12, 5), amount=Decimal("500.00"), status="approved"),
                VehicleMaintenanceRecord(vehicle_id=ordinary.id, maintenance_type="repair", maintenance_date=datetime(2026, 12, 6), amount=Decimal("100.00"), status="approved"),
            ])
            bank_entry = BankLedgerEntry(
                account_id=account.id, entry_type="manual", direction="expense",
                entry_date=date(2026, 12, 7), amount=Decimal("50.00"), category="其他", summary="独立车费",
            )
            bank_income = BankLedgerEntry(
                account_id=account.id, entry_type="manual", direction="income",
                entry_date=date(2026, 12, 9), amount=Decimal("100.00"), category="主营业务收入", summary="未归属业务收入",
            )
            person_1 = AerialPersonnel(name="司机甲", employee_id=employee_1.id, status="active")
            person_2 = AerialPersonnel(name="助手乙", employee_id=employee_2.id, status="active")
            db.add_all([bank_entry, bank_income, person_1, person_2])
            await db.flush()
            ledger = AerialDailyLedger(
                ledger_no="PF-AERIAL-" + uuid4().hex[:8], work_date=datetime(2026, 12, 8),
                aerial_vehicle_id=aerial.id, personnel_id=person_1.id, work_location="报表现场",
                settlement_type="separate", final_amount=Decimal("1000.00"),
                receivable_amount=Decimal("1000.00"), received_amount=Decimal("400.00"),
                unpaid_amount=Decimal("600.00"), payment_status="partial",
            )
            db.add(ledger)
            await db.flush()
            db.add_all([
                AerialLedgerParticipant(ledger_id=ledger.id, personnel_id=person_1.id, role="operator"),
                AerialLedgerParticipant(ledger_id=ledger.id, personnel_id=person_2.id, role="assistant"),
                AerialVehicleCost(aerial_vehicle_id=aerial.id, ledger_id=ledger.id, cost_date=datetime(2026, 12, 8), cost_type="maintenance", amount=Decimal("100.00"), review_status="approved"),
            ])
            salary = SalaryRecord(
                employee_id=employee_1.id, month="2026-12", base_salary=Decimal("100.00"),
                net_salary=Decimal("100.00"), payment_status="calculated",
            )
            db.add(salary)
            await db.flush()
            old_batch = SalaryCostAllocationBatch(salary_record_id=salary.id, version=1, reason="old", component_snapshot={"base_salary": "100"})
            latest_batch = SalaryCostAllocationBatch(salary_record_id=salary.id, version=2, reason="corrected", component_snapshot={"base_salary": "100"})
            db.add_all([old_batch, latest_batch])
            await db.flush()
            db.add_all([
                SalaryCostAllocation(batch_id=old_batch.id, salary_record_id=salary.id, component_key="base_salary", cost_month="2026-12", target_type="vehicle", vehicle_id=ordinary.id, target_name=ordinary.vehicle_name, allocation_method="manual", amount=Decimal("200.00"), position=1, reason="old"),
                SalaryCostAllocation(batch_id=latest_batch.id, salary_record_id=salary.id, component_key="base_salary", cost_month="2026-12", target_type="vehicle", vehicle_id=ordinary.id, target_name=ordinary.vehicle_name, allocation_method="manual", amount=Decimal("80.00"), position=1, reason="corrected"),
                SalaryCostAllocation(batch_id=latest_batch.id, salary_record_id=salary.id, component_key="base_salary", cost_month="2026-12", target_type="aerial", aerial_vehicle_id=aerial.id, target_name=aerial.vehicle_name, allocation_method="manual", amount=Decimal("50.00"), position=2, reason="corrected"),
            ])
            await db.flush()
            await db.execute(FinanceAllocations.insert().values(
                id=uuid4(), entry_id=bank_entry.id, vehicle_id=ordinary.id,
                plate=ordinary.plate_number, name=ordinary.vehicle_name,
                amount=Decimal("50.00"), nature="其他", reason="独立费用",
            ))
            await db.execute(FinanceAllocations.insert().values(
                id=uuid4(), entry_id=bank_income.id, vehicle_id=ordinary.id,
                plate=ordinary.plate_number, name=ordinary.vehicle_name,
                amount=Decimal("100.00"), nature="主营业务收入", reason="现金流测试",
            ))
            ids = {"ordinary": ordinary.id, "aerial": aerial.id, "employee": employee_1.id, "assistant": employee_2.id}
            await db.commit()
        yield engine, ids
    finally:
        async with engine.begin() as conn:
            await conn.execute(text(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE'))
        await engine.dispose()


async def test_vehicle_totals_use_latest_salary_batch_and_include_independent_cash(performance_db):
    engine, ids = performance_db
    async with AsyncSession(engine, expire_on_commit=False) as db:
        result = await FinancePerformanceService(db).list_performance(
            start_date=date(2026, 12, 1), end_date=date(2026, 12, 31), object_type="vehicle"
        )
        row = next(item for item in result["items"] if item["object_id"] == str(ids["ordinary"]))
        assert row["direct_cost"] == "600.00"
        assert row["independent_cost"] == "50.00"
        assert row["labor_cost"] == "80.00"
        assert row["confirmed_cost"] == "730.00"
        assert row["operating_profit"] is None
        assert row["cash_outflow"] == "50.00"
        assert row["cash_inflow"] == "100.00"
        assert row["operating_profit"] is None


async def test_aerial_job_amount_is_not_multiplied_by_people_or_cost_rows(performance_db):
    engine, ids = performance_db
    async with AsyncSession(engine, expire_on_commit=False) as db:
        service = FinancePerformanceService(db)
        result = await service.list_performance(
            start_date=date(2026, 12, 1), end_date=date(2026, 12, 31), object_type="aerial"
        )
        row = next(item for item in result["items"] if item["object_id"] == str(ids["aerial"]))
        assert row["business_revenue"] == "1000.00"
        assert row["received_amount"] == "400.00"
        assert row["receivable_amount"] == "600.00"
        assert row["direct_cost"] == "100.00"
        assert row["labor_cost"] == "50.00"
        assert row["operating_profit"] == "850.00"
        details = await service.details(
            object_type="aerial", object_id=ids["aerial"],
            start_date=date(2026, 12, 1), end_date=date(2026, 12, 31),
        )
        assert sum(Decimal(row["amount"]) for row in details["details"] if row["category"] == "作业收入") == Decimal("1000.00")


async def test_employee_activity_keeps_participant_job_amount_as_reference_only(performance_db):
    engine, ids = performance_db
    async with AsyncSession(engine, expire_on_commit=False) as db:
        result = await FinancePerformanceService(db).personnel_activity(
            start_date=date(2026, 12, 1), end_date=date(2026, 12, 31), employee_id=ids["employee"]
        )
        assert result["items"][0]["aerial_job_amount_reference"] == "1000.00"
        assert result["items"][0]["amount_is_not_personal_revenue"] is True



async def test_job_create_and_replace_with_assistant_without_async_lazy_load(performance_db):
    from app.services.aerial_service import AerialService

    engine, ids = performance_db
    async with AsyncSession(engine, expire_on_commit=False) as db:
        people = dict((await db.execute(select(AerialPersonnel.name, AerialPersonnel.id))).all())
        service = AerialService(db)
        assistant = {"personnel_id": str(people["助手乙"]), "role": "assistant"}
        job = await service.create_ledger({
            "work_date": "2026-12-15", "work_location": "现场",
            "aerial_vehicle_id": str(ids["aerial"]), "personnel_id": str(people["司机甲"]),
            "participants": [assistant],
        })
        assert {p["name"] for p in job["participants"]} == {"司机甲", "助手乙"}
        updated = await service.update_ledger(job["id"], {"participants": [{**assistant, "role": "driver"}]})
        assert {(p["name"], p["role"]) for p in updated["participants"]} == {("司机甲", "operator"), ("助手乙", "driver")}


async def test_pending_history_respects_ids_aliases_and_allocations(performance_db):
    from app.models.finance_category import FinanceCategory, FinanceCategoryAlias

    engine, _ = performance_db
    async with AsyncSession(engine, expire_on_commit=False) as db:
        vehicle = FinanceCategory(name="其他", code="auto", vehicle_required=True)
        other = FinanceCategory(name="非车", code="other")
        db.add_all([vehicle, other])
        await db.flush()
        db.add(FinanceCategoryAlias(category_id=vehicle.id, alias="旧车辆"))
        account_id = await db.scalar(select(CompanyAccount.id))
        for category, cid, reason in [("其他", None, None), ("旧车辆", None, "待核"), ("旧车辆", other.id, None), ("旧车辆", None, None)]:
            db.add(BankLedgerEntry(account_id=account_id, entry_type="manual", direction="expense",
                entry_date=date(2026, 12, 8), amount=Decimal("12.00"), category=category,
                category_id=cid, pending_reason=reason, summary="历史车辆费用"))
        await db.flush()
        svc = FinancePerformanceService(db)
        params = dict(start_date=date(2026, 12, 1), end_date=date(2026, 12, 31), object_type="aerial")
        result = await svc.list_performance(**params)
        assert result["unallocated"]["bank_entries"] == {"count": 3, "amount": "36.00"}
        assert result["items"][0]["job_count"] == 1
        csv = await svc.export_csv(**params)
        assert "暂估经营利润" in csv and "高空作业次数" in csv and ",,1," in csv
