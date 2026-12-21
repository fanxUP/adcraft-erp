from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import and_, func, or_, select

from app.services.vehicle_people import check_dispatch
from app.models.attendance import AttendanceBusinessSource
from app.models.leave import LeaveRequest
from app.models.vehicle import (
    Vehicle,
    VehicleDriver,
    VehicleDispatch,
    VehicleTripRecord,
    VehicleUseRequest,
)
from app.services.operation_log_service import (
    ACTION_CREATE,
    ACTION_STATUS_CHANGE,
    ACTION_UPDATE,
    OBJ_VEHICLE_DISPATCH,
    OBJ_VEHICLE_USE_REQUEST,
    log_operation,
)
from app.services.vehicle_base_service import VehicleServiceBase


def _utc_now() -> datetime:
    """Return naive UTC for the existing vehicle timestamp columns."""
    return datetime.now(UTC).replace(tzinfo=None)


class VehicleDispatchService(VehicleServiceBase):
    # ── 用车申请 ──────────────────────────────────────────────────────────────

    async def list_requests(
        self,
        page: int = 1,
        page_size: int = 20,
        keyword: str | None = None,
        status: str | None = None,
        requester_id: UUID | None = None,
    ) -> tuple[list[dict], int]:
        skip = (page - 1) * page_size
        requests, total = await self.repo.list_requests(
            skip=skip, limit=page_size, keyword=keyword, status=status, requester_id=requester_id
        )
        return [self._request_to_dict(r) for r in requests], total

    async def get_request(self, request_id: UUID) -> dict | None:
        r = await self.repo.get_request_by_id(request_id)
        return self._request_to_dict(r) if r else None

    async def create_request(self, data: dict) -> dict:
        data.setdefault("requester_id", self.current_user.id if self.current_user else None)
        data.setdefault("status", "draft")
        # 生成申请单号
        now = _utc_now()
        count = (await self.db.execute(
            select(func.count()).select_from(VehicleUseRequest).where(
                VehicleUseRequest.created_at >= now.replace(hour=0, minute=0, second=0, microsecond=0)
            )
        )).scalar() or 0
        data["request_no"] = f"YC{now.strftime('%Y%m%d')}{count + 1:03d}"
        r = await self.repo.create_request(data)

        await log_operation(
            db=self.db,
            user_id=self.current_user.id if self.current_user else None,
            user_name=self.current_user.real_name if self.current_user else None,
            object_type=OBJ_VEHICLE_USE_REQUEST,
            object_id=r.id,
            action=ACTION_CREATE,
            ip_address=self.ip_address,
            after_data=self._request_to_dict(r),
        )
        return self._request_to_dict(r)

    async def update_request(self, request_id: UUID, data: dict) -> dict:
        r = await self.repo.get_request_by_id(request_id)
        if not r:
            raise ValueError("用车申请不存在")
        if r.status not in ("draft", "rejected"):
            raise ValueError("只有草稿或被驳回的申请可以编辑")

        before = self._request_to_dict(r)
        r = await self.repo.update_request(r, data)

        await log_operation(
            db=self.db,
            user_id=self.current_user.id if self.current_user else None,
            user_name=self.current_user.real_name if self.current_user else None,
            object_type=OBJ_VEHICLE_USE_REQUEST,
            object_id=r.id,
            action=ACTION_UPDATE,
            ip_address=self.ip_address,
            before_data=before,
            after_data=self._request_to_dict(r),
        )
        return self._request_to_dict(r)

    async def submit_request(self, request_id: UUID) -> dict:
        r = await self.repo.get_request_by_id(request_id)
        if not r:
            raise ValueError("用车申请不存在")
        if r.status not in ("draft", "rejected"):
            raise ValueError("只有草稿或被驳回的申请可以提交")

        before = self._request_to_dict(r)
        r.status = "pending"
        r.approver_id = None
        r.approved_at = None
        r.reject_reason = None
        await self.db.flush()
        await self.db.refresh(r)

        await log_operation(
            db=self.db,
            user_id=self.current_user.id if self.current_user else None,
            user_name=self.current_user.real_name if self.current_user else None,
            object_type=OBJ_VEHICLE_USE_REQUEST,
            object_id=r.id,
            action=ACTION_STATUS_CHANGE,
            ip_address=self.ip_address,
            before_data=before,
            after_data=self._request_to_dict(r),
        )
        return self._request_to_dict(r)

    async def approve_request(self, request_id: UUID) -> dict:
        r = await self.repo.get_request_by_id(request_id)
        if not r:
            raise ValueError("用车申请不存在")
        if r.status != "pending":
            raise ValueError("只有待审批的申请可以审批")

        before = self._request_to_dict(r)
        r.status = "approved"
        r.approver_id = self.current_user.id if self.current_user else None
        r.approved_at = _utc_now()
        await self.db.flush()
        await self.db.refresh(r)

        await log_operation(
            db=self.db,
            user_id=self.current_user.id if self.current_user else None,
            user_name=self.current_user.real_name if self.current_user else None,
            object_type=OBJ_VEHICLE_USE_REQUEST,
            object_id=r.id,
            action=ACTION_STATUS_CHANGE,
            ip_address=self.ip_address,
            before_data=before,
            after_data=self._request_to_dict(r),
        )
        return self._request_to_dict(r)

    async def reject_request(self, request_id: UUID, reject_reason: str) -> dict:
        r = await self.repo.get_request_by_id(request_id)
        if not r:
            raise ValueError("用车申请不存在")
        if r.status != "pending":
            raise ValueError("只有待审批的申请可以驳回")

        before = self._request_to_dict(r)
        r.status = "rejected"
        r.approver_id = self.current_user.id if self.current_user else None
        r.approved_at = _utc_now()
        r.reject_reason = reject_reason
        await self.db.flush()
        await self.db.refresh(r)

        await log_operation(
            db=self.db,
            user_id=self.current_user.id if self.current_user else None,
            user_name=self.current_user.real_name if self.current_user else None,
            object_type=OBJ_VEHICLE_USE_REQUEST,
            object_id=r.id,
            action=ACTION_STATUS_CHANGE,
            ip_address=self.ip_address,
            before_data=before,
            after_data=self._request_to_dict(r),
        )
        return self._request_to_dict(r)

    async def cancel_request(self, request_id: UUID) -> dict:
        r = await self.repo.get_request_by_id(request_id)
        if not r:
            raise ValueError("用车申请不存在")
        if r.status in ("cancelled", "completed", "dispatched"):
            raise ValueError(f"当前状态({r.status})不可取消")

        before = self._request_to_dict(r)
        r.status = "cancelled"
        await self.db.flush()
        await self.db.refresh(r)

        await log_operation(
            db=self.db,
            user_id=self.current_user.id if self.current_user else None,
            user_name=self.current_user.real_name if self.current_user else None,
            object_type=OBJ_VEHICLE_USE_REQUEST,
            object_id=r.id,
            action=ACTION_STATUS_CHANGE,
            ip_address=self.ip_address,
            before_data=before,
            after_data=self._request_to_dict(r),
        )
        return self._request_to_dict(r)

    def _request_to_dict(self, r) -> dict:
        return {
            "id": str(r.id),
            "request_no": r.request_no,
            "requester_id": str(r.requester_id) if r.requester_id else None,
            "requester_name": r.requester.real_name if r.requester else None,
            "reason": r.reason,
            "related_customer_id": str(r.related_customer_id) if r.related_customer_id else None,
            "customer_name": r.customer.name if r.customer else None,
            "related_order_id": str(r.related_order_id) if r.related_order_id else None,
            "related_install_task_id": str(r.related_install_task_id) if r.related_install_task_id else None,
            "start_time": r.start_time.isoformat() if r.start_time else None,
            "expected_return_time": r.expected_return_time.isoformat() if r.expected_return_time else None,
            "destination": r.destination,
            "need_driver": r.need_driver,
            "need_cargo": r.need_cargo,
            "cargo_description": r.cargo_description,
            "estimated_distance_km": float(r.estimated_distance_km) if r.estimated_distance_km else None,
            "status": r.status,
            "approver_id": str(r.approver_id) if r.approver_id else None,
            "approver_name": r.approver.real_name if r.approver else None,
            "approved_at": r.approved_at.isoformat() if r.approved_at else None,
            "reject_reason": r.reject_reason,
            "remark": r.remark,
            "created_at": r.created_at.isoformat() if r.created_at else None,
            "updated_at": r.updated_at.isoformat() if r.updated_at else None,
        }

    # ── 派车管理 ──────────────────────────────────────────────────────────────

    async def list_dispatches(self, page=1, page_size=20, keyword=None, status=None, vehicle_id=None, driver_id=None):
        skip = (page - 1) * page_size
        rows, total = await self.repo.list_dispatches(skip, page_size, keyword, status, vehicle_id, driver_id)
        return [self._dispatch_to_dict(row) for row in rows], total

    async def get_dispatch(self, dispatch_id: UUID) -> dict | None:
        d = await self.repo.get_dispatch_by_id(dispatch_id)
        if not d:
            return None
        detail = self._dispatch_to_dict(d)
        trip = await self.repo.get_trip_by_dispatch_id(d.id)
        detail.update(
            trip_no=trip.trip_no if trip else None,
            start_time=detail["actual_start_time"], return_time=detail["actual_return_time"],
            distance_km=detail["actual_distance_km"],
            start_remark=trip.start_remark if trip else None,
            return_remark=trip.return_remark if trip else None,
        )
        return detail

    @staticmethod
    def _check_trip_snapshot(d, data):
        if "checked" not in data:
            return  # Older integrations do not submit a checklist.
        if not data["checked"]:
            raise ValueError("请先完成车辆检查")
        if d.vehicle_id != data.get("expected_vehicle_id") or d.driver_id != data.get("expected_driver_id"):
            raise ValueError("车辆或司机已变更，请刷新并重新检查")

    async def _dispatch_resources(self, vehicle_id, driver_id, start, end, current=None, starting=False):
        start = datetime.fromisoformat(start) if isinstance(start, str) else start
        end = datetime.fromisoformat(end) if isinstance(end, str) else end
        if start and end and end <= start and not starting:
            raise ValueError("计划返回时间须晚于出车时间")
        day = (start or _utc_now()).date()
        last = max(day, end.date()) if end else day
        ids = {vehicle_id}
        if current:
            ids.add(current.vehicle_id)
        vehicles = {v.id: v for v in await self.db.scalars(
            select(Vehicle).where(Vehicle.id.in_(ids), Vehicle.deleted_at.is_(None))
            .order_by(Vehicle.id).with_for_update().execution_options(populate_existing=True))}
        vehicle = vehicles.get(vehicle_id)
        same = current and current.vehicle_id == vehicle_id
        if not vehicle or vehicle.status not in (("assigned", "available") if same else ("available",)):
            raise ValueError("车辆不存在或当前不可派车")
        for expiry, label in ((vehicle.inspection_expire_date, "年检"), (vehicle.insurance_expire_date, "保险")):
            if expiry and expiry.date() < last:
                raise ValueError(f"车辆{label}有效期未覆盖本次用车")
        if driver_id:
            driver = await self.db.get(VehicleDriver, UUID(str(driver_id)), with_for_update=True, populate_existing=True)
            await check_dispatch(self.db, VehicleDriver, driver_id, start)
            if driver.license_expire_date and driver.license_expire_date.date() < last:
                raise ValueError("驾驶证有效期未覆盖本次用车")
            if driver.hr_employee_id and await self.db.scalar(select(LeaveRequest.id).where(
                LeaveRequest.employee_id == driver.hr_employee_id, LeaveRequest.status == "approved",
                LeaveRequest.start_date <= last, LeaveRequest.end_date >= day).limit(1)):
                raise ValueError("司机用车期间有已批准的请假记录")
        resource = VehicleDispatch.vehicle_id == vehicle_id
        if driver_id:
            resource = or_(resource, VehicleDispatch.driver_id == UUID(str(driver_id)))
        conflict = select(VehicleDispatch.id).where(resource, VehicleDispatch.status.in_(
            ("assigned", "started", "arrived", "completed")))
        if current:
            conflict = conflict.where(VehicleDispatch.id != current.id)
        if start and end and start < end:
            overlap = or_(VehicleDispatch.planned_start_time.is_(None),
                          VehicleDispatch.planned_return_time.is_(None),
                          and_(VehicleDispatch.planned_start_time < end, VehicleDispatch.planned_return_time > start))
            if starting:
                overlap = or_(overlap, VehicleDispatch.status != "assigned")
            conflict = conflict.where(overlap)
        if await self.db.scalar(conflict.limit(1)):
            raise ValueError("车辆或司机已有冲突的派车安排，请核对用车时间")
        return vehicle, vehicles.get(current.vehicle_id) if current else None

    async def create_dispatch(self, data: dict) -> dict:
        # Validate request exists and is approved
        if data.get("request_id"):
            req = await self.db.get(VehicleUseRequest, UUID(data["request_id"]), with_for_update=True, populate_existing=True)
            if not req:
                raise ValueError("用车申请不存在")
            if req.status != "approved":
                raise ValueError("只有已审批的申请可以派车")
            # Copy related info from request if not provided
            for field in ("related_customer_id", "related_order_id", "related_install_task_id", "destination"):
                if not data.get(field) and getattr(req, field, None):
                    data[field] = str(getattr(req, field))
            if not data.get("planned_start_time") and req.start_time:
                data["planned_start_time"] = req.start_time
            if not data.get("planned_return_time") and req.expected_return_time:
                data["planned_return_time"] = req.expected_return_time

        vehicle, _ = await self._dispatch_resources(
            UUID(data["vehicle_id"]), data.get("driver_id"), data.get("planned_start_time"),
            data.get("planned_return_time"))

        # Generate dispatch_no
        now = _utc_now()
        count = (await self.db.execute(
            select(func.count()).select_from(VehicleDispatch).where(
                VehicleDispatch.created_at >= now.replace(hour=0, minute=0, second=0, microsecond=0)
            )
        )).scalar() or 0
        data["dispatch_no"] = f"PC{now.strftime('%Y%m%d')}{count + 1:03d}"
        data["status"] = "assigned"
        data["created_by"] = self.current_user.id if self.current_user else None

        # Convert string IDs
        self._coerce_uuid_fields(data, ("request_id", "vehicle_id", "driver_id", "related_customer_id", "related_order_id", "related_install_task_id"))

        d = await self.repo.create_dispatch(data)

        # Update request status to dispatched
        if d.request_id:
            req = await self.repo.get_request_by_id(d.request_id)
            if req:
                req.status = "dispatched"
                await self.db.flush()

        # Update vehicle status to assigned
        vehicle.status = "assigned"
        await self.db.flush()
        await self.db.refresh(d)

        await log_operation(
            db=self.db,
            user_id=self.current_user.id if self.current_user else None,
            user_name=self.current_user.real_name if self.current_user else None,
            object_type=OBJ_VEHICLE_DISPATCH,
            object_id=d.id,
            action=ACTION_CREATE,
            ip_address=self.ip_address,
            after_data=self._dispatch_to_dict(d),
        )
        return self._dispatch_to_dict(d)

    async def update_dispatch(self, dispatch_id: UUID, data: dict) -> dict:
        d = await self.repo.get_dispatch_by_id(dispatch_id, lock=True)
        if not d:
            raise ValueError("派车单不存在")
        if d.status not in ("assigned",):
            raise ValueError("只有待出车的派车单可以编辑")

        # Check vehicle conflict if time or vehicle changed
        vehicle_id = UUID(data["vehicle_id"]) if data.get("vehicle_id") else d.vehicle_id
        planned_start = data.get("planned_start_time") or d.planned_start_time
        planned_return = data.get("planned_return_time") or d.planned_return_time
        vehicle, previous = await self._dispatch_resources(
            vehicle_id, data.get("driver_id", d.driver_id), planned_start, planned_return, current=d)
        if previous and previous.id != vehicle.id and previous.status == "assigned":
            previous.status = "available"
        vehicle.status = "assigned"

        before = self._dispatch_to_dict(d)

        self._coerce_uuid_fields(data, ("vehicle_id", "driver_id", "related_customer_id", "related_order_id", "related_install_task_id"))

        d = await self.repo.update_dispatch(d, data)

        await log_operation(
            db=self.db,
            user_id=self.current_user.id if self.current_user else None,
            user_name=self.current_user.real_name if self.current_user else None,
            object_type=OBJ_VEHICLE_DISPATCH,
            object_id=d.id,
            action=ACTION_UPDATE,
            ip_address=self.ip_address,
            before_data=before,
            after_data=self._dispatch_to_dict(d),
        )
        return self._dispatch_to_dict(d)

    async def cancel_dispatch(self, dispatch_id: UUID) -> dict:
        d = await self.repo.get_dispatch_by_id(dispatch_id, lock=True)
        if not d:
            raise ValueError("派车单不存在")
        if d.status in ("cancelled", "completed"):
            raise ValueError(f"当前状态({d.status})不可取消")

        before = self._dispatch_to_dict(d)
        d.status = "cancelled"
        await self.db.flush()

        # Restore request status
        if d.request_id:
            req = await self.repo.get_request_by_id(d.request_id)
            if req:
                req.status = "approved"
                await self.db.flush()

        # Restore vehicle status
        vehicle = await self.repo.get_by_id(d.vehicle_id)
        if vehicle and vehicle.status == "assigned":
            vehicle.status = "available"
            await self.db.flush()

        await self.db.refresh(d)

        await log_operation(
            db=self.db,
            user_id=self.current_user.id if self.current_user else None,
            user_name=self.current_user.real_name if self.current_user else None,
            object_type=OBJ_VEHICLE_DISPATCH,
            object_id=d.id,
            action=ACTION_STATUS_CHANGE,
            ip_address=self.ip_address,
            before_data=before,
            after_data=self._dispatch_to_dict(d),
        )
        return self._dispatch_to_dict(d)

    # ── 出车/收车操作 ──────────────────────────────────────────────────────────

    async def start_dispatch(self, dispatch_id: UUID, data: dict) -> dict:
        """出车：记录出车时间和里程"""
        d = await self.repo.get_dispatch_by_id(dispatch_id, lock=True)
        if not d:
            raise ValueError("派车单不存在")
        if d.status != "assigned":
            raise ValueError("只有待出车状态的派车单可以出车")

        before = self._dispatch_to_dict(d)

        self._check_trip_snapshot(d, data)
        await self._dispatch_resources(d.vehicle_id, d.driver_id, data.get("start_time") or _utc_now(),
                                       d.planned_return_time, current=d, starting=True)
        # 更新派车单实际出车时间
        now = _utc_now()
        d.actual_start_time = data.get("start_time") or now
        d.start_mileage = data.get("start_mileage")
        d.status = "started"

        # 创建出车台账（先生成编号，避免 NOT NULL 约束）
        import uuid as _uuid
        trip_id = _uuid.uuid4()
        trip_no = f"TC{now.strftime('%Y%m%d')}{str(trip_id)[:8]}"
        await self.repo.create_trip_record({
            "id": trip_id,
            "trip_no": trip_no,
            "dispatch_id": d.id,
            "vehicle_id": d.vehicle_id,
            "driver_id": d.driver_id,
            "trip_date": d.actual_start_time,
            "start_time": d.actual_start_time,
            "start_mileage": data.get("start_mileage"),
            "start_photo_url": data.get("start_photo_url"),
            "start_remark": ("【出车前已检查】" + (data.get("start_remark") or "")
                                  if data.get("checked") else data.get("start_remark")),
        })

        # 更新车辆状态
        vehicle = await self.repo.get_by_id(d.vehicle_id)
        if vehicle:
            vehicle.status = "in_use"
            await self.db.flush()

        await self.db.flush()
        await self.db.refresh(d)

        await log_operation(
            db=self.db,
            user_id=self.current_user.id if self.current_user else None,
            user_name=self.current_user.real_name if self.current_user else None,
            object_type=OBJ_VEHICLE_DISPATCH,
            object_id=d.id,
            action=ACTION_STATUS_CHANGE,
            ip_address=self.ip_address,
            before_data=before,
            after_data=self._dispatch_to_dict(d),
        )
        return self._dispatch_to_dict(d)

    async def arrive_dispatch(self, dispatch_id: UUID, data: dict) -> dict:
        """到达现场"""
        d = await self.repo.get_dispatch_by_id(dispatch_id, lock=True)
        if not d:
            raise ValueError("派车单不存在")
        if d.status != "started":
            raise ValueError("只有已出车状态可以标记到达")

        before = self._dispatch_to_dict(d)
        d.status = "arrived"

        # 更新台账
        trip = await self.repo.get_trip_by_dispatch_id(d.id)
        if trip:
            await self.repo.update_trip_record(trip, {
                "return_remark": "【到达】" + data["arrive_remark"] if data.get("arrive_remark") else None,
            })

        await self.db.flush()
        await self.db.refresh(d)

        await log_operation(
            db=self.db,
            user_id=self.current_user.id if self.current_user else None,
            user_name=self.current_user.real_name if self.current_user else None,
            object_type=OBJ_VEHICLE_DISPATCH,
            object_id=d.id,
            action=ACTION_STATUS_CHANGE,
            ip_address=self.ip_address,
            before_data=before,
            after_data=self._dispatch_to_dict(d),
        )
        return self._dispatch_to_dict(d)

    async def finish_dispatch(self, dispatch_id: UUID, data: dict) -> dict:
        """完工"""
        d = await self.repo.get_dispatch_by_id(dispatch_id, lock=True)
        if not d:
            raise ValueError("派车单不存在")
        if d.status != "arrived":
            raise ValueError("只有已到达状态可以标记完工")

        before = self._dispatch_to_dict(d)
        d.status = "completed"

        await self.db.flush()
        await self.db.refresh(d)

        await log_operation(
            db=self.db,
            user_id=self.current_user.id if self.current_user else None,
            user_name=self.current_user.real_name if self.current_user else None,
            object_type=OBJ_VEHICLE_DISPATCH,
            object_id=d.id,
            action=ACTION_STATUS_CHANGE,
            ip_address=self.ip_address,
            before_data=before,
            after_data=self._dispatch_to_dict(d),
        )
        return self._dispatch_to_dict(d)

    async def return_dispatch(self, dispatch_id: UUID, data: dict) -> dict:
        """收车：记录收车时间和里程"""
        d = await self.repo.get_dispatch_by_id(dispatch_id, lock=True)
        if not d:
            raise ValueError("派车单不存在")
        if d.status not in ("completed", "arrived", "started"):
            raise ValueError(f"当前状态({d.status})不可收车")

        self._check_trip_snapshot(d, data)
        if data.get("abnormal_flag") and not (data.get("abnormal_description") or "").strip():
            raise ValueError("请填写车辆异常情况")
        returned_at = data.get("return_time") or _utc_now()
        if getattr(d, "actual_start_time", None) and returned_at < d.actual_start_time:
            raise ValueError("收车时间不能早于出车时间")
        trip_ids = select(VehicleTripRecord.id).where(VehicleTripRecord.dispatch_id == d.id)
        confirmed_source = await self.db.scalar(
            select(AttendanceBusinessSource.id)
            .where(
                AttendanceBusinessSource.status == "confirmed",
                or_(
                    and_(
                        AttendanceBusinessSource.source_type == "vehicle_dispatch",
                        AttendanceBusinessSource.source_id == d.id,
                    ),
                    and_(
                        AttendanceBusinessSource.source_type == "vehicle_trip",
                        AttendanceBusinessSource.source_id.in_(trip_ids),
                    ),
                ),
            )
            .limit(1)
        )
        if confirmed_source:
            raise ValueError("该派车业务依据已由人事确认，不能再修改收车信息")

        before = self._dispatch_to_dict(d)

        end_mileage = data.get("end_mileage")
        if d.start_mileage is not None and end_mileage is not None:
            distance = float(end_mileage) - float(d.start_mileage)
            if distance < 0:
                raise ValueError("收车里程不能小于出车里程")
            d.actual_distance_km = round(distance, 2)

        d.actual_return_time = returned_at
        d.end_mileage = end_mileage

        # 异常处理
        abnormal = data.get("abnormal_flag", False)
        d.abnormal_flag = abnormal
        d.abnormal_description = data.get("abnormal_description")
        d.status = "returned"

        # 更新台账
        trip = await self.repo.get_trip_by_dispatch_id(d.id)
        if trip:
            update_data = {
                "return_time": d.actual_return_time,
                "end_mileage": data.get("end_mileage"),
                "distance_km": d.actual_distance_km,
                "return_photo_url": data.get("return_photo_url"),
                "return_remark": "\n".join(filter(None, (
                    trip.return_remark if isinstance(trip.return_remark, str) else None,
                    ("【收车后已检查】" if data.get("checked") else "") + (data.get("return_remark") or ""),
                ))) or None,
                "abnormal_flag": abnormal,
                "abnormal_description": data.get("abnormal_description"),
            }
            await self.repo.update_trip_record(trip, update_data)

        # 更新车辆状态
        vehicle = await self.repo.get_by_id(d.vehicle_id)
        if vehicle:
            if abnormal:
                vehicle.status = "maintenance"
            else:
                vehicle.status = "available"

        await self.db.flush()
        await self.db.refresh(d)

        await log_operation(
            db=self.db,
            user_id=self.current_user.id if self.current_user else None,
            user_name=self.current_user.real_name if self.current_user else None,
            object_type=OBJ_VEHICLE_DISPATCH,
            object_id=d.id,
            action=ACTION_STATUS_CHANGE,
            ip_address=self.ip_address,
            before_data=before,
            after_data=self._dispatch_to_dict(d),
        )
        return self._dispatch_to_dict(d)

    # ── 出车/收车台账 ──────────────────────────────────────────────────────────

    async def list_trip_records(self, page=1, page_size=20, vehicle_id=None, driver_id=None):
        skip = (page - 1) * page_size
        records, total = await self.repo.list_trip_records(skip, page_size, vehicle_id, driver_id)
        return [self._trip_to_dict(r) for r in records], total

    async def get_trip_record(self, trip_id: UUID) -> dict | None:
        r = await self.repo.get_trip_record_by_id(trip_id)
        return self._trip_to_dict(r) if r else None

    def _trip_to_dict(self, t) -> dict:
        return {
            "id": str(t.id),
            "trip_no": t.trip_no,
            "dispatch_id": str(t.dispatch_id) if t.dispatch_id else None,
            "dispatch_no": t.dispatch.dispatch_no if t.dispatch else None,
            "vehicle_id": str(t.vehicle_id) if t.vehicle_id else None,
            "vehicle_name": t.vehicle.vehicle_name if t.vehicle else None,
            "plate_number": t.vehicle.plate_number if t.vehicle else None,
            "driver_id": str(t.driver_id) if t.driver_id else None,
            "driver_name": t.driver.driver_name if t.driver else None,
            "trip_date": t.trip_date.isoformat() if t.trip_date else None,
            "start_time": t.start_time.isoformat() if t.start_time else None,
            "return_time": t.return_time.isoformat() if t.return_time else None,
            "start_mileage": float(t.start_mileage) if t.start_mileage is not None else None,
            "end_mileage": float(t.end_mileage) if t.end_mileage is not None else None,
            "distance_km": float(t.distance_km) if t.distance_km is not None else None,
            "start_photo_url": t.start_photo_url,
            "return_photo_url": t.return_photo_url,
            "start_remark": t.start_remark,
            "return_remark": t.return_remark,
            "abnormal_flag": t.abnormal_flag,
            "abnormal_description": t.abnormal_description,
            "created_at": t.created_at.isoformat() if t.created_at else None,
            "updated_at": t.updated_at.isoformat() if t.updated_at else None,
        }

    def _dispatch_to_dict(self, d) -> dict:
        return {
            "id": str(d.id),
            "dispatch_no": d.dispatch_no,
            "request_id": str(d.request_id) if d.request_id else None,
            "request_no": d.request.request_no if d.request else None,
            "vehicle_id": str(d.vehicle_id) if d.vehicle_id else None,
            "vehicle_name": d.vehicle.vehicle_name if d.vehicle else None,
            "plate_number": d.vehicle.plate_number if d.vehicle else None,
            "driver_id": str(d.driver_id) if d.driver_id else None,
            "driver_name": d.driver.driver_name if d.driver else None,
            "companions": d.companions,
            "related_customer_id": str(d.related_customer_id) if d.related_customer_id else None,
            "related_order_id": str(d.related_order_id) if d.related_order_id else None,
            "related_install_task_id": str(d.related_install_task_id) if d.related_install_task_id else None,
            "start_location": d.start_location,
            "destination": d.destination,
            "planned_start_time": d.planned_start_time.isoformat() if d.planned_start_time else None,
            "planned_return_time": d.planned_return_time.isoformat() if d.planned_return_time else None,
            "actual_start_time": d.actual_start_time.isoformat() if d.actual_start_time else None,
            "actual_return_time": d.actual_return_time.isoformat() if d.actual_return_time else None,
            "start_mileage": float(d.start_mileage) if d.start_mileage is not None else None,
            "end_mileage": float(d.end_mileage) if d.end_mileage is not None else None,
            "actual_distance_km": float(d.actual_distance_km) if d.actual_distance_km is not None else None,
            "abnormal_flag": d.abnormal_flag,
            "abnormal_description": d.abnormal_description,
            "status": d.status,
            "remark": d.remark,
            "created_by": str(d.created_by) if d.created_by else None,
            "created_at": d.created_at.isoformat() if d.created_at else None,
            "updated_at": d.updated_at.isoformat() if d.updated_at else None,
        }
