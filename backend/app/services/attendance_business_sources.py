"""Read work evidence and record human attendance decisions without recalculating wages."""

from __future__ import annotations

from datetime import date, datetime, time, timedelta
from decimal import Decimal
from uuid import NAMESPACE_URL, UUID, uuid5

from sqlalchemy import and_, exists, or_, select

from app.models.aerial import (
    AerialDailyLedger,
    AerialLedgerParticipant,
    AerialPersonnel,
    AerialVehicle,
)
from app.models.attendance import AttendanceBusinessSource, AttendanceRecord
from app.models.employee import Employee
from app.models.leave import LeaveRequest
from app.models.vehicle import Vehicle, VehicleDispatch, VehicleDriver, VehicleTripRecord

SOURCE_TYPES = {"aerial_participant", "aerial_ledger_primary", "vehicle_trip", "vehicle_dispatch"}


class AttendanceBusinessSourceService:
    def __init__(self, db):
        self.db = db

    @staticmethod
    def _source_id(source_type: str, source_id: UUID) -> UUID:
        return uuid5(NAMESPACE_URL, f"attendance-business:{source_type}:{source_id}")

    @staticmethod
    def _to_day(value):
        if isinstance(value, datetime):
            return value.date()
        if isinstance(value, date):
            return value
        return date.fromisoformat(str(value)[:10])

    async def _source(self, source_type: str, source_id: UUID) -> dict | None:
        if source_type not in SOURCE_TYPES:
            raise ValueError("出勤依据类型无效")

        if source_type == "aerial_participant":
            row = (
                await self.db.execute(
                    select(AerialLedgerParticipant, AerialDailyLedger, AerialPersonnel, AerialVehicle, Employee)
                    .join(AerialDailyLedger, AerialDailyLedger.id == AerialLedgerParticipant.ledger_id)
                    .join(AerialPersonnel, AerialPersonnel.id == AerialLedgerParticipant.personnel_id)
                    .join(AerialVehicle, AerialVehicle.id == AerialDailyLedger.aerial_vehicle_id)
                    .join(Employee, Employee.id == AerialPersonnel.employee_id)
                    .where(
                        AerialLedgerParticipant.id == source_id,
                        AerialLedgerParticipant.is_active.is_(True),
                        AerialPersonnel.deleted_at.is_(None),
                        AerialPersonnel.status == "active",
                        Employee.deleted_at.is_(None),
                    )
                )
            ).first()
            if not row:
                return None
            participant, ledger, personnel, vehicle, employee = row
            return {
                "source_type": source_type,
                "source_id": participant.id,
                "employee_id": employee.id,
                "employee_name": employee.name,
                "business_date": self._to_day(ledger.work_date),
                "role": participant.role,
                "start_time": participant.work_start_time or ledger.actual_start_time,
                "end_time": participant.work_end_time or ledger.actual_end_time,
                "vehicle_label": f"{vehicle.plate_number} · {vehicle.vehicle_name}",
                "source_label": f"高空车作业 {ledger.ledger_no}",
                "snapshot": {
                    "ledger_id": str(ledger.id),
                    "ledger_no": ledger.ledger_no,
                    "participant_id": str(participant.id),
                    "personnel_id": str(personnel.id),
                    "personnel_name": personnel.name,
                    "role": participant.role,
                    "vehicle_id": str(vehicle.id),
                    "vehicle_label": f"{vehicle.plate_number} · {vehicle.vehicle_name}",
                },
            }

        if source_type == "aerial_ledger_primary":
            has_primary_participant = exists(
                select(AerialLedgerParticipant.id).where(
                    AerialLedgerParticipant.ledger_id == AerialDailyLedger.id,
                    AerialLedgerParticipant.personnel_id == AerialDailyLedger.personnel_id,
                    AerialLedgerParticipant.role == "operator",
                    AerialLedgerParticipant.is_active.is_(True),
                )
            )
            row = (
                await self.db.execute(
                    select(AerialDailyLedger, AerialPersonnel, AerialVehicle, Employee)
                    .join(AerialPersonnel, AerialPersonnel.id == AerialDailyLedger.personnel_id)
                    .join(AerialVehicle, AerialVehicle.id == AerialDailyLedger.aerial_vehicle_id)
                    .join(Employee, Employee.id == AerialPersonnel.employee_id)
                    .where(
                        AerialDailyLedger.id == source_id,
                        ~has_primary_participant,
                        AerialPersonnel.deleted_at.is_(None),
                        AerialPersonnel.status == "active",
                        Employee.deleted_at.is_(None),
                    )
                )
            ).first()
            if not row:
                return None
            ledger, personnel, vehicle, employee = row
            return {
                "source_type": source_type,
                "source_id": ledger.id,
                "employee_id": employee.id,
                "employee_name": employee.name,
                "business_date": self._to_day(ledger.work_date),
                "role": "operator",
                "start_time": ledger.actual_start_time,
                "end_time": ledger.actual_end_time,
                "vehicle_label": f"{vehicle.plate_number} · {vehicle.vehicle_name}",
                "source_label": f"高空车作业 {ledger.ledger_no}（历史主操作员）",
                "snapshot": {
                    "ledger_id": str(ledger.id),
                    "ledger_no": ledger.ledger_no,
                    "personnel_id": str(personnel.id),
                    "personnel_name": personnel.name,
                    "role": "operator",
                    "vehicle_id": str(vehicle.id),
                    "vehicle_label": f"{vehicle.plate_number} · {vehicle.vehicle_name}",
                },
            }

        if source_type == "vehicle_trip":
            row = (
                await self.db.execute(
                    select(VehicleTripRecord, VehicleDispatch, Vehicle, VehicleDriver, Employee)
                    .join(VehicleDispatch, VehicleDispatch.id == VehicleTripRecord.dispatch_id)
                    .join(Vehicle, Vehicle.id == VehicleTripRecord.vehicle_id)
                    .join(VehicleDriver, VehicleDriver.id == VehicleTripRecord.driver_id)
                    .join(Employee, Employee.id == VehicleDriver.hr_employee_id)
                    .where(
                        VehicleTripRecord.id == source_id,
                        VehicleDispatch.status.in_(("arrived", "completed", "returned")),
                        VehicleDriver.deleted_at.is_(None),
                        VehicleDriver.status == "active",
                        Employee.deleted_at.is_(None),
                    )
                )
            ).first()
            if not row:
                return None
            trip, dispatch, vehicle, driver, employee = row
            day_value = trip.trip_date or trip.start_time or dispatch.actual_start_time
            if not day_value:
                return None
            return {
                "source_type": source_type,
                "source_id": trip.id,
                "employee_id": employee.id,
                "employee_name": employee.name,
                "business_date": self._to_day(day_value),
                "role": "driver",
                "start_time": trip.start_time or dispatch.actual_start_time,
                "end_time": trip.return_time or dispatch.actual_return_time,
                "vehicle_label": f"{vehicle.plate_number} · {vehicle.vehicle_name}",
                "source_label": f"车辆行车记录 {trip.trip_no}",
                "snapshot": {
                    "trip_id": str(trip.id),
                    "trip_no": trip.trip_no,
                    "dispatch_id": str(dispatch.id),
                    "dispatch_no": dispatch.dispatch_no,
                    "driver_id": str(driver.id),
                    "driver_name": driver.driver_name,
                    "vehicle_id": str(vehicle.id),
                    "vehicle_label": f"{vehicle.plate_number} · {vehicle.vehicle_name}",
                },
            }

        has_trip = exists(
            select(VehicleTripRecord.id).where(VehicleTripRecord.dispatch_id == VehicleDispatch.id)
        )
        row = (
            await self.db.execute(
                select(VehicleDispatch, Vehicle, VehicleDriver, Employee)
                .join(Vehicle, Vehicle.id == VehicleDispatch.vehicle_id)
                .join(VehicleDriver, VehicleDriver.id == VehicleDispatch.driver_id)
                .join(Employee, Employee.id == VehicleDriver.hr_employee_id)
                .where(
                    VehicleDispatch.id == source_id,
                    ~has_trip,
                    VehicleDispatch.status.in_(("arrived", "completed", "returned")),
                    VehicleDispatch.actual_start_time.is_not(None),
                    VehicleDriver.deleted_at.is_(None),
                    VehicleDriver.status == "active",
                    Employee.deleted_at.is_(None),
                )
            )
        ).first()
        if not row:
            return None
        dispatch, vehicle, driver, employee = row
        return {
            "source_type": source_type,
            "source_id": dispatch.id,
            "employee_id": employee.id,
            "employee_name": employee.name,
            "business_date": self._to_day(dispatch.actual_start_time),
            "role": "driver",
            "start_time": dispatch.actual_start_time,
            "end_time": dispatch.actual_return_time,
            "vehicle_label": f"{vehicle.plate_number} · {vehicle.vehicle_name}",
            "source_label": f"派车单 {dispatch.dispatch_no}",
            "snapshot": {
                "dispatch_id": str(dispatch.id),
                "dispatch_no": dispatch.dispatch_no,
                "driver_id": str(driver.id),
                "driver_name": driver.driver_name,
                "vehicle_id": str(vehicle.id),
                "vehicle_label": f"{vehicle.plate_number} · {vehicle.vehicle_name}",
            },
        }

    async def _lock_source_parent(self, source_type: str, source_id: UUID) -> None:
        """Serialize review against edits to the business record being reviewed.

        Writers for aerial work and vehicle dispatches lock the parent ledger/dispatch
        row before changing the evidence. Re-read the source only after acquiring this
        lock so a reviewer can never confirm a stale pre-edit snapshot.
        """
        if source_type == "aerial_participant":
            ledger_id = await self.db.scalar(
                select(AerialLedgerParticipant.ledger_id).where(
                    AerialLedgerParticipant.id == source_id
                )
            )
            if ledger_id:
                await self.db.scalar(
                    select(AerialDailyLedger.id)
                    .where(AerialDailyLedger.id == ledger_id)
                    .with_for_update()
                )
                await self.db.scalar(
                    select(AerialLedgerParticipant.id)
                    .where(AerialLedgerParticipant.id == source_id)
                    .with_for_update()
                )
        elif source_type == "aerial_ledger_primary":
            await self.db.scalar(
                select(AerialDailyLedger.id)
                .where(AerialDailyLedger.id == source_id)
                .with_for_update()
            )
        elif source_type == "vehicle_trip":
            dispatch_id = await self.db.scalar(
                select(VehicleTripRecord.dispatch_id).where(VehicleTripRecord.id == source_id)
            )
            if dispatch_id:
                await self.db.scalar(
                    select(VehicleDispatch.id)
                    .where(VehicleDispatch.id == dispatch_id)
                    .with_for_update()
                )
                await self.db.scalar(
                    select(VehicleTripRecord.id)
                    .where(VehicleTripRecord.id == source_id)
                    .with_for_update()
                )
        elif source_type == "vehicle_dispatch":
            await self.db.scalar(
                select(VehicleDispatch.id)
                .where(VehicleDispatch.id == source_id)
                .with_for_update()
            )

    async def list_sources(self, start_date: date | None = None, end_date: date | None = None, status: str | None = None):
        end_date = end_date or date.today()
        start_date = start_date or end_date - timedelta(days=30)
        if start_date > end_date:
            raise ValueError("开始日期不能晚于结束日期")
        if (end_date - start_date).days > 366:
            raise ValueError("单次最多查询366天")

        refs: list[tuple[str, UUID]] = []
        aerial = (
            await self.db.execute(
                select(AerialLedgerParticipant.id)
                .join(AerialPersonnel, AerialPersonnel.id == AerialLedgerParticipant.personnel_id)
                .join(AerialDailyLedger, AerialDailyLedger.id == AerialLedgerParticipant.ledger_id)
                .where(
                    AerialLedgerParticipant.is_active.is_(True),
                    AerialPersonnel.employee_id.is_not(None),
                    AerialDailyLedger.work_date >= datetime.combine(start_date, time.min),
                    AerialDailyLedger.work_date < datetime.combine(end_date + timedelta(days=1), time.min),
                )
                .order_by(AerialDailyLedger.work_date, AerialLedgerParticipant.id)
                .limit(1000)
            )
        ).scalars().all()
        refs.extend(("aerial_participant", value) for value in aerial)

        has_primary = exists(
            select(AerialLedgerParticipant.id).where(
                AerialLedgerParticipant.ledger_id == AerialDailyLedger.id,
                AerialLedgerParticipant.personnel_id == AerialDailyLedger.personnel_id,
                AerialLedgerParticipant.role == "operator",
                AerialLedgerParticipant.is_active.is_(True),
            )
        )
        legacy_primary = (
            await self.db.execute(
                select(AerialDailyLedger.id)
                .join(AerialPersonnel, AerialPersonnel.id == AerialDailyLedger.personnel_id)
                .where(
                    ~has_primary,
                    AerialPersonnel.employee_id.is_not(None),
                    AerialDailyLedger.work_date >= datetime.combine(start_date, time.min),
                    AerialDailyLedger.work_date < datetime.combine(end_date + timedelta(days=1), time.min),
                )
                .order_by(AerialDailyLedger.work_date, AerialDailyLedger.id)
                .limit(1000)
            )
        ).scalars().all()
        refs.extend(("aerial_ledger_primary", value) for value in legacy_primary)

        trip_ids = (
            await self.db.execute(
                select(VehicleTripRecord.id)
                .join(VehicleDispatch, VehicleDispatch.id == VehicleTripRecord.dispatch_id)
                .join(VehicleDriver, VehicleDriver.id == VehicleTripRecord.driver_id)
                .where(
                    VehicleDriver.hr_employee_id.is_not(None),
                    VehicleDispatch.status.in_(("arrived", "completed", "returned")),
                    or_(
                        and_(VehicleTripRecord.trip_date >= datetime.combine(start_date, time.min), VehicleTripRecord.trip_date < datetime.combine(end_date + timedelta(days=1), time.min)),
                        and_(VehicleTripRecord.trip_date.is_(None), VehicleTripRecord.start_time >= datetime.combine(start_date, time.min), VehicleTripRecord.start_time < datetime.combine(end_date + timedelta(days=1), time.min)),
                    ),
                )
                .order_by(VehicleTripRecord.trip_date, VehicleTripRecord.id)
                .limit(1000)
            )
        ).scalars().all()
        refs.extend(("vehicle_trip", value) for value in trip_ids)

        has_trip = exists(select(VehicleTripRecord.id).where(VehicleTripRecord.dispatch_id == VehicleDispatch.id))
        dispatch_ids = (
            await self.db.execute(
                select(VehicleDispatch.id)
                .join(VehicleDriver, VehicleDriver.id == VehicleDispatch.driver_id)
                .where(
                    ~has_trip,
                    VehicleDriver.hr_employee_id.is_not(None),
                    VehicleDispatch.status.in_(("arrived", "completed", "returned")),
                    VehicleDispatch.actual_start_time >= datetime.combine(start_date, time.min),
                    VehicleDispatch.actual_start_time < datetime.combine(end_date + timedelta(days=1), time.min),
                )
                .order_by(VehicleDispatch.actual_start_time, VehicleDispatch.id)
                .limit(1000)
            )
        ).scalars().all()
        refs.extend(("vehicle_dispatch", value) for value in dispatch_ids)

        candidates = []
        for source_type, source_id in refs:
            data = await self._source(source_type, source_id)
            if data and start_date <= data["business_date"] <= end_date:
                candidates.append(data)
        if not candidates:
            return []

        source_ids = [row["source_id"] for row in candidates]
        decisions = (
            await self.db.execute(
                select(AttendanceBusinessSource).where(AttendanceBusinessSource.source_id.in_(source_ids))
            )
        ).scalars().all()
        decision_map = {(row.source_type, row.source_id): row for row in decisions}
        employee_ids = {row["employee_id"] for row in candidates}
        days = {row["business_date"] for row in candidates}
        attendance_rows = (
            await self.db.execute(
                select(AttendanceRecord).where(
                    AttendanceRecord.employee_id.in_(employee_ids),
                    AttendanceRecord.date.in_(days),
                )
            )
        ).scalars().all()
        attendance_map = {(row.employee_id, row.date): row for row in attendance_rows}
        leave_rows = (
            await self.db.execute(
                select(LeaveRequest).where(
                    LeaveRequest.employee_id.in_(employee_ids),
                    LeaveRequest.start_date <= max(days),
                    LeaveRequest.end_date >= min(days),
                    LeaveRequest.status.in_(("pending", "approved")),
                )
            )
        ).scalars().all()

        result = []
        for row in candidates:
            decision = decision_map.get((row["source_type"], row["source_id"]))
            attendance = attendance_map.get((row["employee_id"], row["business_date"]))
            leave_conflicts = [
                {"leave_type": leave.leave_type, "status": leave.status}
                for leave in leave_rows
                if leave.employee_id == row["employee_id"]
                and leave.start_date <= row["business_date"] <= leave.end_date
            ]
            conflicts = []
            if attendance and attendance.source != "vehicle_business":
                conflicts.append("该日已有其他考勤记录，确认时不会覆盖")
            if leave_conflicts:
                conflicts.append("该日存在待审批或已批准请假")
            result.append({
                "id": str(self._source_id(row["source_type"], row["source_id"])),
                "source_type": row["source_type"],
                "source_id": str(row["source_id"]),
                "employee_id": str(row["employee_id"]),
                "employee_name": row["employee_name"],
                "business_date": row["business_date"].isoformat(),
                "role": row["role"],
                "start_time": row["start_time"].isoformat() if row["start_time"] else None,
                "end_time": row["end_time"].isoformat() if row["end_time"] else None,
                "vehicle_label": row["vehicle_label"],
                "source_label": row["source_label"],
                "source_snapshot": row["snapshot"],
                "attendance_record_id": str(attendance.id) if attendance else None,
                "leave_conflicts": leave_conflicts,
                "conflicts": conflicts,
                "status": decision.status if decision else "pending",
                "decision_reason": decision.decision_reason if decision else None,
                "reviewed_at": decision.reviewed_at.isoformat() if decision and decision.reviewed_at else None,
            })
        if status:
            result = [row for row in result if row["status"] == status]
        result.sort(key=lambda row: (row["business_date"], row["employee_name"], row["source_type"], row["source_id"]))
        return result

    async def confirm(self, source_type: str, source_id: UUID, reviewer_id: UUID, reason: str | None = None):
        await self._lock_source_parent(source_type, source_id)
        source = await self._source(source_type, source_id)
        if not source:
            raise ValueError("业务依据不存在、未完成或人员已解除关联")
        employee = await self.db.scalar(
            select(Employee)
            .where(Employee.id == source["employee_id"])
            .with_for_update(of=Employee)
        )
        if not employee or employee.deleted_at is not None or employee.employment_status != "active":
            raise ValueError("员工已离职或不存在，不能自动生成出勤")
        existing = await self.db.scalar(
            select(AttendanceBusinessSource)
            .where(
                AttendanceBusinessSource.source_type == source_type,
                AttendanceBusinessSource.source_id == source_id,
            )
            .with_for_update()
        )
        if existing:
            if existing.status == "confirmed":
                return {"id": str(existing.id), "status": existing.status, "attendance_record_id": str(existing.attendance_record_id) if existing.attendance_record_id else None}
            raise ValueError("该依据已拒绝，需修正源业务记录后重新生成依据")

        day = source["business_date"]
        leaves = (
            await self.db.execute(
                select(LeaveRequest).where(
                    LeaveRequest.employee_id == employee.id,
                    LeaveRequest.start_date <= day,
                    LeaveRequest.end_date >= day,
                    LeaveRequest.status.in_(("pending", "approved")),
                )
            )
        ).scalars().all()
        if any(leave.status == "approved" for leave in leaves):
            raise ValueError("当天已有批准的请假记录，请先由人事核实冲突")

        attendance = await self.db.scalar(
            select(AttendanceRecord)
            .where(AttendanceRecord.employee_id == employee.id, AttendanceRecord.date == day)
            .with_for_update()
        )
        conflict = bool(leaves or (attendance and attendance.source != "vehicle_business"))
        reason = (reason or "").strip()
        if conflict and not reason:
            raise ValueError("该日存在考勤或待审批请假冲突，请填写人工复核说明")
        if attendance and attendance.source != "vehicle_business" and (
            attendance.check_in_status in ("absent", "leave")
            or attendance.check_out_status in ("absent", "leave")
        ):
            raise ValueError("已有考勤记录标记为缺勤或请假，不能由业务依据自动覆盖")

        if attendance is None:
            attendance = AttendanceRecord(
                employee_id=employee.id,
                date=day,
                check_in_time=source["start_time"],
                check_out_time=source["end_time"],
                check_in_status="normal",
                check_out_status="normal",
                source="vehicle_business",
                overtime_hours=Decimal("0.0"),
                remark="经人工确认的车辆/高空车业务依据；未自动计算加班或提成",
            )
            self.db.add(attendance)
            await self.db.flush()
        elif attendance.source == "vehicle_business":
            if source["start_time"] and (not attendance.check_in_time or source["start_time"] < attendance.check_in_time):
                attendance.check_in_time = source["start_time"]
            if source["end_time"] and (not attendance.check_out_time or source["end_time"] > attendance.check_out_time):
                attendance.check_out_time = source["end_time"]

        decision = AttendanceBusinessSource(
            id=self._source_id(source_type, source_id),
            employee_id=employee.id,
            business_date=day,
            source_type=source_type,
            source_id=source_id,
            attendance_record_id=attendance.id,
            source_snapshot=source["snapshot"],
            status="confirmed",
            decision_reason=reason or None,
            reviewed_by=reviewer_id,
            reviewed_at=datetime.now(),
        )
        self.db.add(decision)
        await self.db.flush()
        return {"id": str(decision.id), "status": decision.status, "attendance_record_id": str(attendance.id)}

    async def reject(self, source_type: str, source_id: UUID, reviewer_id: UUID, reason: str):
        reason = (reason or "").strip()
        if not reason:
            raise ValueError("拒绝业务依据须填写原因")
        await self._lock_source_parent(source_type, source_id)
        source = await self._source(source_type, source_id)
        if not source:
            raise ValueError("业务依据不存在、未完成或人员已解除关联")
        await self.db.execute(
            select(Employee.id).where(Employee.id == source["employee_id"]).with_for_update()
        )
        existing = await self.db.scalar(
            select(AttendanceBusinessSource)
            .where(
                AttendanceBusinessSource.source_type == source_type,
                AttendanceBusinessSource.source_id == source_id,
            )
            .with_for_update()
        )
        if existing:
            if existing.status == "rejected" and existing.decision_reason == reason:
                return {"id": str(existing.id), "status": existing.status}
            raise ValueError("已确认依据不能直接拒绝，请由人事复核后处理")
        decision = AttendanceBusinessSource(
            id=self._source_id(source_type, source_id),
            employee_id=source["employee_id"],
            business_date=source["business_date"],
            source_type=source_type,
            source_id=source_id,
            source_snapshot=source["snapshot"],
            status="rejected",
            decision_reason=reason,
            reviewed_by=reviewer_id,
            reviewed_at=datetime.now(),
        )
        self.db.add(decision)
        await self.db.flush()
        return {"id": str(decision.id), "status": decision.status}
