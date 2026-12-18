"""Reviewed vehicle work evidence creates at most one attendance row per employee/day."""

import asyncio
import os
from datetime import date, datetime
from decimal import Decimal
from uuid import uuid4

import pytest
import pytest_asyncio
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

import app.main  # noqa: F401 - register complete model graph
from app.models.aerial import AerialDailyLedger, AerialPersonnel, AerialVehicle
from app.models.attendance import AttendanceBusinessSource, AttendanceRecord
from app.models.employee import Employee
from app.models.leave import LeaveRequest
from app.models.user import User
from app.models.base import Base
from app.models.vehicle import Vehicle, VehicleDispatch, VehicleDriver, VehicleTripRecord
from app.services.attendance_business_sources import AttendanceBusinessSourceService
from app.services.vehicle_dispatch_service import VehicleDispatchService


pytestmark = pytest.mark.asyncio


@pytest_asyncio.fixture
async def attendance_db():
    url = os.getenv("EXPENDITURE_TEST_URL")
    if not url:
        if os.getenv("CI_REQUIRE_DATABASE_TESTS") == "1":
            pytest.fail("missing isolated PostgreSQL test URL")
        pytest.skip("requires explicitly isolated PostgreSQL")
    schema = "attendance_sources_" + uuid4().hex
    engine = create_async_engine(url, connect_args={"server_settings": {"search_path": schema}})
    try:
        async with engine.begin() as conn:
            await conn.execute(text(f'CREATE SCHEMA "{schema}"'))
            await conn.run_sync(Base.metadata.create_all)
        async with AsyncSession(engine, expire_on_commit=False) as db:
            reviewer = User(username="attendance-reviewer-" + uuid4().hex, password_hash="test-hash")
            employee = Employee(employee_no="AS-" + uuid4().hex[:8], name="测试员工", employment_status="active")
            vehicle = AerialVehicle(plate_number="AS" + uuid4().hex[:6], vehicle_name="考勤测试车")
            road_vehicle = Vehicle(
                plate_number="AT" + uuid4().hex[:6],
                vehicle_name="车辆考勤测试车",
                vehicle_type="van",
            )
            db.add_all([reviewer, employee, vehicle, road_vehicle])
            await db.flush()
            personnel = AerialPersonnel(name="测试操作员", employee_id=employee.id, status="active")
            driver = VehicleDriver(driver_name="测试司机", hr_employee_id=employee.id, status="active")
            db.add_all([personnel, driver])
            await db.flush()
            ledgers = []
            for index, (start_hour, start_minute, end_hour, end_minute) in enumerate(
                ((8, 30, 10, 0), (13, 0, 15, 0)), start=1
            ):
                ledger = AerialDailyLedger(
                    ledger_no=f"AS-{uuid4().hex[:12]}",
                    work_date=datetime(2026, 12, 10),
                    aerial_vehicle_id=vehicle.id,
                    personnel_id=personnel.id,
                    work_location="测试地点",
                    actual_start_time=datetime(2026, 12, 10, start_hour, start_minute),
                    actual_end_time=datetime(2026, 12, 10, end_hour, end_minute),
                    final_amount=Decimal("0.00"),
                    receivable_amount=Decimal("0.00"),
                    received_amount=Decimal("0.00"),
                    unpaid_amount=Decimal("0.00"),
                )
                db.add(ledger)
                ledgers.append(ledger)
            leave_employee = Employee(
                employee_no="AS-" + uuid4().hex[:8], name="请假员工", employment_status="active"
            )
            db.add(leave_employee)
            await db.flush()
            leave_personnel = AerialPersonnel(name="请假员工", employee_id=leave_employee.id, status="active")
            db.add(leave_personnel)
            await db.flush()
            leave_ledger = AerialDailyLedger(
                ledger_no=f"AS-{uuid4().hex[:12]}",
                work_date=datetime(2026, 12, 11),
                aerial_vehicle_id=vehicle.id,
                personnel_id=leave_personnel.id,
                work_location="测试地点",
            )
            leave = LeaveRequest(
                employee_id=leave_employee.id,
                leave_type="annual",
                start_date=date(2026, 12, 11),
                end_date=date(2026, 12, 11),
                duration_days=Decimal("1.0"),
                reason="测试",
                status="approved",
            )
            db.add_all([leave_ledger, leave])
            await db.flush()
            dispatch = VehicleDispatch(
                dispatch_no=f"AS-{uuid4().hex[:12]}",
                vehicle_id=road_vehicle.id,
                driver_id=driver.id,
                actual_start_time=datetime(2026, 12, 10, 7, 30),
                status="completed",
            )
            db.add(dispatch)
            await db.flush()
            trip = VehicleTripRecord(
                trip_no=f"AS-{uuid4().hex[:12]}",
                dispatch_id=dispatch.id,
                vehicle_id=road_vehicle.id,
                driver_id=driver.id,
                trip_date=dispatch.actual_start_time,
                start_time=dispatch.actual_start_time,
            )
            db.add(trip)
            await db.flush()
            ids = {
                "reviewer": reviewer.id,
                "employee": employee.id,
                "ledgers": [row.id for row in ledgers],
                "leave_ledger": leave_ledger.id,
                "leave_employee": leave_employee.id,
                "dispatch": dispatch.id,
                "trip": trip.id,
            }
            await db.commit()
        yield engine, ids
    finally:
        async with engine.begin() as conn:
            await conn.execute(text(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE'))
        await engine.dispose()


async def test_two_jobs_for_employee_day_merge_into_one_attendance_record(attendance_db):
    engine, ids = attendance_db
    async with AsyncSession(engine, expire_on_commit=False) as db, db.begin():
        service = AttendanceBusinessSourceService(db)
        first = await service.confirm("aerial_ledger_primary", ids["ledgers"][0], ids["reviewer"])
        second = await service.confirm("aerial_ledger_primary", ids["ledgers"][1], ids["reviewer"])
        assert first["attendance_record_id"] == second["attendance_record_id"]
        assert await db.scalar(select(func.count()).select_from(AttendanceRecord)) == 1
        record = await db.get(AttendanceRecord, first["attendance_record_id"])
        assert record.check_in_time == datetime(2026, 12, 10, 8, 30)
        assert record.check_out_time == datetime(2026, 12, 10, 15, 0)
        assert record.overtime_hours == Decimal("0.0")
        assert await db.scalar(select(func.count()).select_from(AttendanceBusinessSource)) == 2


async def test_confirmation_uses_latest_aerial_snapshot_after_waiting_for_edit_lock(attendance_db):
    engine, ids = attendance_db
    async with AsyncSession(engine, expire_on_commit=False) as editor:
        await editor.begin()
        ledger = await editor.scalar(
            select(AerialDailyLedger)
            .where(AerialDailyLedger.id == ids["ledgers"][0])
            .with_for_update()
        )
        async with AsyncSession(engine, expire_on_commit=False) as reviewer, reviewer.begin():
            service = AttendanceBusinessSourceService(reviewer)
            waiting_for_lock = asyncio.Event()
            acquire_lock = service._lock_source_parent

            async def notify_then_lock(source_type, source_id):
                waiting_for_lock.set()
                await acquire_lock(source_type, source_id)

            service._lock_source_parent = notify_then_lock
            confirmation = asyncio.create_task(
                service.confirm("aerial_ledger_primary", ids["ledgers"][0], ids["reviewer"])
            )
            await asyncio.wait_for(waiting_for_lock.wait(), timeout=2)
            await asyncio.sleep(0.05)
            ledger.actual_end_time = datetime(2026, 12, 10, 16, 30)
            await editor.commit()

            result = await asyncio.wait_for(confirmation, timeout=5)
            attendance = await reviewer.get(AttendanceRecord, result["attendance_record_id"])
            assert attendance.check_out_time == datetime(2026, 12, 10, 16, 30)
        await editor.close()


async def test_rejection_keeps_audit_without_creating_attendance(attendance_db):
    engine, ids = attendance_db
    async with AsyncSession(engine, expire_on_commit=False) as db, db.begin():
        result = await AttendanceBusinessSourceService(db).reject(
            "aerial_ledger_primary", ids["ledgers"][0], ids["reviewer"], "凭证不足"
        )
        assert result["status"] == "rejected"
        assert await db.scalar(select(func.count()).select_from(AttendanceRecord)) == 0
        repeated = await AttendanceBusinessSourceService(db).reject(
            "aerial_ledger_primary", ids["ledgers"][0], ids["reviewer"], "凭证不足"
        )
        assert repeated["id"] == result["id"]


async def test_approved_leave_blocks_confirmation(attendance_db):
    engine, ids = attendance_db
    async with AsyncSession(engine, expire_on_commit=False) as db, db.begin():
        with pytest.raises(ValueError, match="批准的请假"):
            await AttendanceBusinessSourceService(db).confirm(
                "aerial_ledger_primary", ids["leave_ledger"], ids["reviewer"], "人工核对"
            )
        assert await db.scalar(select(func.count()).select_from(AttendanceRecord)) == 0
        assert await db.scalar(
            select(func.count()).select_from(AttendanceBusinessSource).where(
                AttendanceBusinessSource.employee_id == ids["leave_employee"]
            )
        ) == 0


async def test_confirmed_vehicle_trip_cannot_be_changed_by_return_dispatch(attendance_db):
    engine, ids = attendance_db
    async with AsyncSession(engine, expire_on_commit=False) as db, db.begin():
        db.add(
            AttendanceBusinessSource(
                employee_id=ids["employee"],
                business_date=date(2026, 12, 10),
                source_type="vehicle_trip",
                source_id=ids["trip"],
                source_snapshot={"trip_id": str(ids["trip"])},
                status="confirmed",
                reviewed_by=ids["reviewer"],
                reviewed_at=datetime(2026, 12, 18),
            )
        )
        await db.flush()

        with pytest.raises(ValueError, match="已由人事确认"):
            await VehicleDispatchService(db).return_dispatch(
                ids["dispatch"], {"return_time": "2026-12-10T18:00:00", "end_mileage": 120}
            )

        dispatch = await db.get(VehicleDispatch, ids["dispatch"])
        assert dispatch.actual_return_time is None
        assert dispatch.status == "completed"
