from datetime import datetime
from uuid import UUID

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.vehicle import Vehicle, VehicleDriver
from app.services.vehicle_dispatch_service import VehicleDispatchService
from tests.test_aerial_receipt_matches import receipt_db


@pytest.mark.asyncio
async def test_change_vehicle_and_preflight_conflict(receipt_db):
    engine, _ = receipt_db
    async with AsyncSession(engine, expire_on_commit=False) as db:
        a, b = [Vehicle(plate_number=n, vehicle_name=n, vehicle_type="van") for n in ["A", "B"]]
        driver = VehicleDriver(driver_name="Test")
        db.add_all([a, b, driver])
        await db.flush()
        service = VehicleDispatchService(db)
        plan = dict(driver_id=str(driver.id), planned_start_time=datetime(2026, 12, 1, 9),
                    planned_return_time=datetime(2026, 12, 1, 12))
        row = await service.create_dispatch(dict(plan, vehicle_id=str(a.id)))
        with pytest.raises(ValueError, match="冲突"):
            await service.create_dispatch(dict(plan, vehicle_id=str(b.id)))
        await service.update_dispatch(UUID(row["id"]), {"vehicle_id": str(b.id)})
        assert a.status == "available" and b.status == "assigned"
        driver.license_expire_date = datetime(2026, 11, 30)
        await db.flush()
        with pytest.raises(ValueError, match="驾驶证"):
            await service.start_dispatch(UUID(row["id"]), {"start_time": plan["planned_start_time"]})
        driver.license_expire_date = datetime(2027, 1, 1)
        await db.flush()
        check = dict(checked=True, expected_vehicle_id=a.id, expected_driver_id=driver.id)
        key = UUID(row["id"])
        with pytest.raises(ValueError, match="变更"):
            await service.start_dispatch(key, check)
        check["expected_vehicle_id"] = b.id
        await service.start_dispatch(key, dict(check, start_time=plan["planned_start_time"], start_mileage=0))
        await service.arrive_dispatch(key, {"arrive_remark": "已到达"})
        await service.return_dispatch(key, dict(check, return_time=plan["planned_return_time"], end_mileage=8))
        detail = await service.get_dispatch(key)
        assert detail["distance_km"] == 8 and "已到达" in detail["return_remark"]

        next_plan = dict(
            vehicle_id=str(b.id),
            driver_id=str(driver.id),
            planned_start_time=datetime(2026, 12, 2, 9),
            planned_return_time=datetime(2026, 12, 2, 12),
        )
        next_dispatch = await service.create_dispatch(next_plan)
        await service.start_dispatch(UUID(next_dispatch["id"]), dict(
            checked=True,
            expected_vehicle_id=b.id,
            expected_driver_id=driver.id,
            start_time=next_plan["planned_start_time"],
            start_mileage=8,
        ))
        next_result = await service.get_dispatch(UUID(next_dispatch["id"]))
        assert next_result["status"] == "started"


@pytest.mark.asyncio
async def test_aerial_preflight_and_exception(receipt_db):
    from app.models.aerial import AerialDailyLedger
    from app.schemas.aerial import AerialSafetyCheckCreate
    from app.services.aerial_service import AerialService

    engine, ids = receipt_db
    async with AsyncSession(engine, expire_on_commit=False) as db:
        service = AerialService(db)
        ledger = await db.get(AerialDailyLedger, ids["ledgers"][0])
        ledger.plate_number = ledger.aerial_vehicle.plate_number
        ledger.personnel.license_type = "B2"
        expiry = datetime(2027, 1, 1)
        ledger.personnel.license_expire_date = expiry
        ledger.aerial_vehicle.inspection_expire_date = expiry
        ledger.aerial_vehicle.insurance_expire_date = expiry
        await db.flush()
        data = AerialSafetyCheckCreate(ledger_id=str(ledger.id), check_type="before_work").model_dump()
        with pytest.raises(ValueError, match="变更"):
            await service.create_safety_check(dict(data, expected_assignment=[]))
        assert (await service.create_safety_check(data))["check_result"] == "passed"
        result = await service.create_safety_check(dict(data, check_type="after_work", brake_ok=False,
                                                       issue_description="异常制动"))
        assert result["check_result"] == "failed" and ledger.abnormal_flag
        with pytest.raises(ValueError, match="结束"):
            await service.create_safety_check(data)
