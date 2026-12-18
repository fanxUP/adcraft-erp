from uuid import UUID
from datetime import datetime
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select, func, or_, and_

from app.models.vehicle import (
    Vehicle, VehicleDriver, VehicleUseRequest, VehicleDispatch, VehicleTripRecord,
    VehicleFuelRecord, VehicleMaintenanceRecord, VehicleCostAllocation,
    VehicleCertificate, VehicleIncident, VehicleAttachment,
)


class VehicleRepository:
    def __init__(self, db: AsyncSession):
        self.db = db

    # ── 车辆档案 ──────────────────────────────────────────────────────────────

    async def get_by_id(self, vehicle_id: UUID) -> Vehicle | None:
        result = await self.db.execute(select(Vehicle).where(Vehicle.id == vehicle_id, Vehicle.deleted_at.is_(None)))
        return result.scalar_one_or_none()

    async def get_by_plate(self, plate_number: str) -> Vehicle | None:
        result = await self.db.execute(select(Vehicle).where(Vehicle.plate_number == plate_number, Vehicle.deleted_at.is_(None)))
        return result.scalar_one_or_none()

    async def list_vehicles(
        self,
        skip: int = 0,
        limit: int = 20,
        keyword: str | None = None,
        vehicle_type: str | None = None,
        status: str | None = None,
        driver_id: UUID | None = None,
    ) -> tuple[list[Vehicle], int]:
        q = select(Vehicle).where(Vehicle.deleted_at.is_(None))
        if keyword:
            q = q.where(
                Vehicle.plate_number.ilike(f"%{keyword}%")
                | Vehicle.vehicle_name.ilike(f"%{keyword}%")
            )
        if vehicle_type:
            q = q.where(Vehicle.vehicle_type == vehicle_type)
        if status:
            q = q.where(Vehicle.status == status)
        if driver_id:
            q = q.where(Vehicle.default_driver_id == driver_id)

        count_q = select(func.count()).select_from(q.subquery())
        total = (await self.db.execute(count_q)).scalar()

        q = q.order_by(Vehicle.created_at.desc()).offset(skip).limit(limit)
        result = await self.db.execute(q)
        return list(result.scalars().all()), total

    async def list_expiring_vehicles(self, days: int = 30) -> list[Vehicle]:
        """保险/年检在 N 天内到期或已过期的车辆（未删除）。"""
        from datetime import timedelta
        deadline = datetime.now() + timedelta(days=days)
        q = select(Vehicle).where(
            Vehicle.deleted_at.is_(None),
            or_(
                and_(
                    Vehicle.insurance_expire_date.isnot(None),
                    Vehicle.insurance_expire_date <= deadline,
                ),
                and_(
                    Vehicle.inspection_expire_date.isnot(None),
                    Vehicle.inspection_expire_date <= deadline,
                ),
            ),
        ).order_by(Vehicle.plate_number)
        result = await self.db.execute(q)
        return list(result.scalars().all())

    async def create_vehicle(self, data: dict) -> Vehicle:
        vehicle = Vehicle(**data)
        self.db.add(vehicle)
        await self.db.flush()
        await self.db.refresh(vehicle)
        return vehicle

    async def update_vehicle(self, vehicle: Vehicle, data: dict) -> Vehicle:
        for k, v in data.items():
            if v is not None:
                setattr(vehicle, k, v)
        await self.db.flush()
        await self.db.refresh(vehicle)
        return vehicle

    async def soft_delete_vehicle(self, vehicle: Vehicle) -> Vehicle:
        vehicle.deleted_at = datetime.now()
        await self.db.flush()
        return vehicle

    # ── 司机档案 ──────────────────────────────────────────────────────────────

    async def get_driver_by_id(self, driver_id: UUID) -> VehicleDriver | None:
        result = await self.db.execute(select(VehicleDriver).where(VehicleDriver.id == driver_id, VehicleDriver.deleted_at.is_(None)))
        return result.scalar_one_or_none()

    async def list_drivers(
        self,
        skip: int = 0,
        limit: int = 20,
        keyword: str | None = None,
        status: str | None = None,
    ) -> tuple[list[VehicleDriver], int]:
        q = select(VehicleDriver).where(VehicleDriver.deleted_at.is_(None))
        if keyword:
            q = q.where(
                VehicleDriver.driver_name.ilike(f"%{keyword}%")
                | VehicleDriver.phone.ilike(f"%{keyword}%")
            )
        if status:
            q = q.where(VehicleDriver.status == status)

        count_q = select(func.count()).select_from(q.subquery())
        total = (await self.db.execute(count_q)).scalar()

        q = q.order_by(VehicleDriver.created_at.desc()).offset(skip).limit(limit)
        result = await self.db.execute(q)
        return list(result.scalars().all()), total

    async def create_driver(self, data: dict) -> VehicleDriver:
        driver = VehicleDriver(**data)
        self.db.add(driver)
        await self.db.flush()
        await self.db.refresh(driver)
        return driver

    async def update_driver(self, driver: VehicleDriver, data: dict) -> VehicleDriver:
        for k, v in data.items():
            if v is not None:
                setattr(driver, k, v)
        await self.db.flush()
        await self.db.refresh(driver)
        return driver

    async def soft_delete_driver(self, driver: VehicleDriver) -> VehicleDriver:
        driver.deleted_at = datetime.now()
        await self.db.flush()
        return driver

    # ── 用车申请 ──────────────────────────────────────────────────────────────

    async def get_request_by_id(self, request_id: UUID) -> VehicleUseRequest | None:
        result = await self.db.execute(select(VehicleUseRequest).where(VehicleUseRequest.id == request_id))
        return result.scalar_one_or_none()

    async def list_requests(
        self,
        skip: int = 0,
        limit: int = 20,
        keyword: str | None = None,
        status: str | None = None,
        requester_id: UUID | None = None,
    ) -> tuple[list[VehicleUseRequest], int]:
        q = select(VehicleUseRequest)
        if keyword:
            q = q.where(
                VehicleUseRequest.reason.ilike(f"%{keyword}%")
                | VehicleUseRequest.destination.ilike(f"%{keyword}%")
            )
        if status:
            q = q.where(VehicleUseRequest.status == status)
        if requester_id:
            q = q.where(VehicleUseRequest.requester_id == requester_id)

        count_q = select(func.count()).select_from(q.subquery())
        total = (await self.db.execute(count_q)).scalar()

        q = q.order_by(VehicleUseRequest.created_at.desc()).offset(skip).limit(limit)
        result = await self.db.execute(q)
        return list(result.scalars().all()), total

    async def create_request(self, data: dict) -> VehicleUseRequest:
        req = VehicleUseRequest(**data)
        self.db.add(req)
        await self.db.flush()
        await self.db.refresh(req)
        return req

    async def update_request(self, req: VehicleUseRequest, data: dict) -> VehicleUseRequest:
        for k, v in data.items():
            if v is not None:
                setattr(req, k, v)
        await self.db.flush()
        await self.db.refresh(req)
        return req

    # ── 派车单 ──────────────────────────────────────────────────────────────────

    async def get_dispatch_by_id(self, dispatch_id: UUID, *, lock: bool = False) -> VehicleDispatch | None:
        query = select(VehicleDispatch).where(VehicleDispatch.id == dispatch_id)
        if lock:
            query = query.with_for_update().execution_options(populate_existing=True)
        result = await self.db.execute(query)
        return result.scalar_one_or_none()

    async def list_dispatches(
        self,
        skip: int = 0,
        limit: int = 20,
        keyword: str | None = None,
        status: str | None = None,
        vehicle_id: UUID | None = None,
        driver_id: UUID | None = None,
    ) -> tuple[list[VehicleDispatch], int]:
        q = select(VehicleDispatch)
        if keyword:
            q = q.where(
                VehicleDispatch.dispatch_no.ilike(f"%{keyword}%")
                | VehicleDispatch.destination.ilike(f"%{keyword}%")
            )
        if status:
            q = q.where(VehicleDispatch.status == status)
        if vehicle_id:
            q = q.where(VehicleDispatch.vehicle_id == vehicle_id)
        if driver_id:
            q = q.where(VehicleDispatch.driver_id == driver_id)

        count_q = select(func.count()).select_from(q.subquery())
        total = (await self.db.execute(count_q)).scalar()

        q = q.order_by(VehicleDispatch.created_at.desc()).offset(skip).limit(limit)
        result = await self.db.execute(q)
        return list(result.scalars().all()), total

    async def create_dispatch(self, data: dict) -> VehicleDispatch:
        d = VehicleDispatch(**data)
        self.db.add(d)
        await self.db.flush()
        await self.db.refresh(d)
        return d

    async def update_dispatch(self, d: VehicleDispatch, data: dict) -> VehicleDispatch:
        for k, v in data.items():
            if v is not None:
                setattr(d, k, v)
        await self.db.flush()
        await self.db.refresh(d)
        return d

    async def check_vehicle_conflict(
        self,
        vehicle_id: UUID,
        planned_start: datetime,
        planned_return: datetime,
        exclude_id: UUID | None = None,
    ) -> bool:
        """Check if vehicle has time conflict with existing dispatches."""
        q = select(VehicleDispatch).where(
            VehicleDispatch.vehicle_id == vehicle_id,
            VehicleDispatch.status.notin_(["cancelled"]),
            VehicleDispatch.planned_start_time.isnot(None),
            VehicleDispatch.planned_return_time.isnot(None),
            VehicleDispatch.planned_start_time < planned_return,
            VehicleDispatch.planned_return_time > planned_start,
        )
        if exclude_id:
            q = q.where(VehicleDispatch.id != exclude_id)
        result = await self.db.execute(q)
        return result.scalar_one_or_none() is not None

    # ── 出车/收车台账 ──────────────────────────────────────────────────────────

    async def get_trip_record_by_id(self, trip_id: UUID) -> VehicleTripRecord | None:
        result = await self.db.execute(select(VehicleTripRecord).where(VehicleTripRecord.id == trip_id))
        return result.scalar_one_or_none()

    async def get_trip_by_dispatch_id(self, dispatch_id: UUID) -> VehicleTripRecord | None:
        result = await self.db.execute(select(VehicleTripRecord).where(VehicleTripRecord.dispatch_id == dispatch_id))
        return result.scalar_one_or_none()

    async def list_trip_records(
        self,
        skip: int = 0,
        limit: int = 20,
        vehicle_id: UUID | None = None,
        driver_id: UUID | None = None,
    ) -> tuple[list[VehicleTripRecord], int]:
        q = select(VehicleTripRecord)
        if vehicle_id:
            q = q.where(VehicleTripRecord.vehicle_id == vehicle_id)
        if driver_id:
            q = q.where(VehicleTripRecord.driver_id == driver_id)

        count_q = select(func.count()).select_from(q.subquery())
        total = (await self.db.execute(count_q)).scalar()

        q = q.order_by(VehicleTripRecord.created_at.desc()).offset(skip).limit(limit)
        result = await self.db.execute(q)
        return list(result.scalars().all()), total

    async def create_trip_record(self, data: dict) -> VehicleTripRecord:
        t = VehicleTripRecord(**data)
        self.db.add(t)
        await self.db.flush()
        await self.db.refresh(t)
        return t

    async def update_trip_record(self, t: VehicleTripRecord, data: dict) -> VehicleTripRecord:
        for k, v in data.items():
            if v is not None:
                setattr(t, k, v)
        await self.db.flush()
        await self.db.refresh(t)
        return t

    # ── 油费记录 ──────────────────────────────────────────────────────────────────

    async def get_fuel_record_by_id(self, record_id: UUID) -> VehicleFuelRecord | None:
        result = await self.db.execute(select(VehicleFuelRecord).where(VehicleFuelRecord.id == record_id))
        return result.scalar_one_or_none()

    async def list_fuel_records(
        self, skip: int = 0, limit: int = 20, vehicle_id: UUID | None = None,
        driver_id: UUID | None = None, status: str | None = None,
    ) -> tuple[list[VehicleFuelRecord], int]:
        q = select(VehicleFuelRecord)
        if vehicle_id:
            q = q.where(VehicleFuelRecord.vehicle_id == vehicle_id)
        if driver_id:
            q = q.where(VehicleFuelRecord.driver_id == driver_id)
        if status:
            q = q.where(VehicleFuelRecord.status == status)
        count_q = select(func.count()).select_from(q.subquery())
        total = (await self.db.execute(count_q)).scalar()
        q = q.order_by(VehicleFuelRecord.created_at.desc()).offset(skip).limit(limit)
        result = await self.db.execute(q)
        return list(result.scalars().all()), total

    async def create_fuel_record(self, data: dict) -> VehicleFuelRecord:
        r = VehicleFuelRecord(**data)
        self.db.add(r)
        await self.db.flush()
        await self.db.refresh(r)
        return r

    async def update_fuel_record(self, r: VehicleFuelRecord, data: dict) -> VehicleFuelRecord:
        for k, v in data.items():
            if v is not None:
                setattr(r, k, v)
        await self.db.flush()
        await self.db.refresh(r)
        return r

    # ── 维修保养记录 ──────────────────────────────────────────────────────────────

    async def get_maintenance_record_by_id(self, record_id: UUID) -> VehicleMaintenanceRecord | None:
        result = await self.db.execute(select(VehicleMaintenanceRecord).where(VehicleMaintenanceRecord.id == record_id))
        return result.scalar_one_or_none()

    async def list_maintenance_records(
        self, skip: int = 0, limit: int = 20, vehicle_id: UUID | None = None,
        maintenance_type: str | None = None, status: str | None = None,
    ) -> tuple[list[VehicleMaintenanceRecord], int]:
        q = select(VehicleMaintenanceRecord)
        if vehicle_id:
            q = q.where(VehicleMaintenanceRecord.vehicle_id == vehicle_id)
        if maintenance_type:
            q = q.where(VehicleMaintenanceRecord.maintenance_type == maintenance_type)
        if status:
            q = q.where(VehicleMaintenanceRecord.status == status)
        count_q = select(func.count()).select_from(q.subquery())
        total = (await self.db.execute(count_q)).scalar()
        q = q.order_by(VehicleMaintenanceRecord.created_at.desc()).offset(skip).limit(limit)
        result = await self.db.execute(q)
        return list(result.scalars().all()), total

    async def create_maintenance_record(self, data: dict) -> VehicleMaintenanceRecord:
        r = VehicleMaintenanceRecord(**data)
        self.db.add(r)
        await self.db.flush()
        await self.db.refresh(r)
        return r

    async def update_maintenance_record(self, r: VehicleMaintenanceRecord, data: dict) -> VehicleMaintenanceRecord:
        for k, v in data.items():
            if v is not None:
                setattr(r, k, v)
        await self.db.flush()
        await self.db.refresh(r)
        return r

    # ── 通用费用记录 ──────────────────────────────────────────────────────────────

    async def get_cost_allocation_by_id(self, cost_id: UUID) -> VehicleCostAllocation | None:
        result = await self.db.execute(select(VehicleCostAllocation).where(VehicleCostAllocation.id == cost_id))
        return result.scalar_one_or_none()

    async def list_cost_allocations(
        self, skip: int = 0, limit: int = 20, vehicle_id: UUID | None = None,
        cost_type: str | None = None, source_type: str | None = None,
    ) -> tuple[list[VehicleCostAllocation], int]:
        q = select(VehicleCostAllocation)
        if vehicle_id:
            q = q.where(VehicleCostAllocation.vehicle_id == vehicle_id)
        if cost_type:
            q = q.where(VehicleCostAllocation.cost_type == cost_type)
        if source_type:
            q = q.where(VehicleCostAllocation.source_type == source_type)
        count_q = select(func.count()).select_from(q.subquery())
        total = (await self.db.execute(count_q)).scalar()
        q = q.order_by(VehicleCostAllocation.created_at.desc()).offset(skip).limit(limit)
        result = await self.db.execute(q)
        return list(result.scalars().all()), total

    async def create_cost_allocation(self, data: dict) -> VehicleCostAllocation:
        c = VehicleCostAllocation(**data)
        self.db.add(c)
        await self.db.flush()
        await self.db.refresh(c)
        return c

    async def update_cost_allocation(self, c: VehicleCostAllocation, data: dict) -> VehicleCostAllocation:
        for k, v in data.items():
            if v is not None:
                setattr(c, k, v)
        await self.db.flush()
        await self.db.refresh(c)
        return c

    # ── 保险/年检/证件 ──────────────────────────────────────────────────────────

    async def get_certificate_by_id(self, cert_id: UUID) -> VehicleCertificate | None:
        result = await self.db.execute(select(VehicleCertificate).where(VehicleCertificate.id == cert_id))
        return result.scalar_one_or_none()

    async def list_certificates(
        self, skip: int = 0, limit: int = 20,
        vehicle_id: UUID | None = None,
        certificate_type: str | None = None,
        status: str | None = None,
    ) -> tuple[list[VehicleCertificate], int]:
        q = select(VehicleCertificate)
        if vehicle_id:
            q = q.where(VehicleCertificate.vehicle_id == vehicle_id)
        if certificate_type:
            q = q.where(VehicleCertificate.certificate_type == certificate_type)
        if status:
            q = q.where(VehicleCertificate.status == status)
        count_q = select(func.count()).select_from(q.subquery())
        total = (await self.db.execute(count_q)).scalar()
        q = q.order_by(VehicleCertificate.expire_date.asc().nullslast()).offset(skip).limit(limit)
        result = await self.db.execute(q)
        return list(result.scalars().all()), total

    async def list_expiring_certificates(
        self, days: int = 30, vehicle_id: UUID | None = None,
    ) -> list[VehicleCertificate]:
        """List certificates expiring within N days."""
        from datetime import datetime, timedelta
        now = datetime.utcnow()
        deadline = now + timedelta(days=days)
        q = select(VehicleCertificate).where(
            VehicleCertificate.status == "active",
            VehicleCertificate.expire_date.isnot(None),
            VehicleCertificate.expire_date <= deadline,
        )
        if vehicle_id:
            q = q.where(VehicleCertificate.vehicle_id == vehicle_id)
        q = q.order_by(VehicleCertificate.expire_date.asc())
        result = await self.db.execute(q)
        return list(result.scalars().all())

    async def create_certificate(self, data: dict) -> VehicleCertificate:
        c = VehicleCertificate(**data)
        self.db.add(c)
        await self.db.flush()
        await self.db.refresh(c)
        return c

    async def update_certificate(self, c: VehicleCertificate, data: dict) -> VehicleCertificate:
        for k, v in data.items():
            if v is not None:
                setattr(c, k, v)
        await self.db.flush()
        await self.db.refresh(c)
        return c

    async def delete_certificate(self, c: VehicleCertificate) -> None:
        await self.db.delete(c)
        await self.db.flush()

    # ── 违章/事故/异常 ──────────────────────────────────────────────────────────

    async def get_incident_by_id(self, incident_id: UUID) -> VehicleIncident | None:
        result = await self.db.execute(select(VehicleIncident).where(VehicleIncident.id == incident_id))
        return result.scalar_one_or_none()

    async def list_incidents(
        self, skip: int = 0, limit: int = 20,
        vehicle_id: UUID | None = None,
        incident_type: str | None = None,
        status: str | None = None,
        driver_id: UUID | None = None,
    ) -> tuple[list[VehicleIncident], int]:
        q = select(VehicleIncident)
        if vehicle_id:
            q = q.where(VehicleIncident.vehicle_id == vehicle_id)
        if incident_type:
            q = q.where(VehicleIncident.incident_type == incident_type)
        if status:
            q = q.where(VehicleIncident.status == status)
        if driver_id:
            q = q.where(VehicleIncident.driver_id == driver_id)
        count_q = select(func.count()).select_from(q.subquery())
        total = (await self.db.execute(count_q)).scalar()
        q = q.order_by(VehicleIncident.created_at.desc()).offset(skip).limit(limit)
        result = await self.db.execute(q)
        return list(result.scalars().all()), total

    async def create_incident(self, data: dict) -> VehicleIncident:
        i = VehicleIncident(**data)
        self.db.add(i)
        await self.db.flush()
        await self.db.refresh(i)
        return i

    async def update_incident(self, i: VehicleIncident, data: dict) -> VehicleIncident:
        for k, v in data.items():
            if v is not None:
                setattr(i, k, v)
        await self.db.flush()
        await self.db.refresh(i)
        return i

    async def delete_incident(self, i: VehicleIncident) -> None:
        await self.db.delete(i)
        await self.db.flush()

    # ── 车辆附件 ─────────────────────────────────────────────────────────────

    async def list_vehicle_attachments(self, vehicle_id: UUID, attachment_type: str | None = None) -> list[VehicleAttachment]:
        q = select(VehicleAttachment).where(VehicleAttachment.vehicle_id == vehicle_id)
        if attachment_type:
            q = q.where(VehicleAttachment.attachment_type == attachment_type)
        q = q.order_by(VehicleAttachment.uploaded_at.desc())
        rows = (await self.db.execute(q)).scalars().all()
        return list(rows)

    async def create_vehicle_attachment(self, data: dict) -> VehicleAttachment:
        obj = VehicleAttachment(**data)
        self.db.add(obj)
        await self.db.flush()
        await self.db.refresh(obj)
        return obj

    async def delete_vehicle_attachment(self, attachment_id: UUID) -> VehicleAttachment | None:
        obj = (await self.db.execute(
            select(VehicleAttachment).where(VehicleAttachment.id == attachment_id)
        )).scalar_one_or_none()
        if obj:
            await self.db.delete(obj)
            await self.db.flush()
        return obj
