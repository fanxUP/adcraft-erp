from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import and_, func, or_, select

from app.services.vehicle_people import check_dispatch
from app.models.attendance import AttendanceBusinessSource
from app.models.vehicle import (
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
        return await self.repo.list_dispatches(skip, page_size, keyword, status, vehicle_id, driver_id)

    async def get_dispatch(self, dispatch_id: UUID) -> dict | None:
        d = await self.repo.get_dispatch_by_id(dispatch_id)
        if not d:
            return None
        return self._dispatch_to_dict(d)

    async def create_dispatch(self, data: dict) -> dict:
        # Validate request exists and is approved
        if data.get("request_id"):
            req = await self.repo.get_request_by_id(UUID(data["request_id"]))
            if not req:
                raise ValueError("用车申请不存在")
            if req.status != "approved":
                raise ValueError("只有已审批的申请可以派车")
            # Copy related info from request if not provided
            for field in ("related_customer_id", "related_order_id", "related_install_task_id", "destination"):
                if not data.get(field) and getattr(req, field, None):
                    data[field] = str(getattr(req, field))
            if not data.get("planned_start_time") and req.start_time:
                data["planned_start_time"] = req.start_time.isoformat()
            if not data.get("planned_return_time") and req.expected_return_time:
                data["planned_return_time"] = req.expected_return_time.isoformat()

        # Validate vehicle
        vehicle = await self.repo.get_by_id(UUID(data["vehicle_id"]))
        if not vehicle:
            raise ValueError("车辆不存在")
        if vehicle.status not in ("available",):
            raise ValueError(f"车辆当前状态({vehicle.status})不可派车")

        # Validate driver if provided
        if data.get("driver_id"):
            await check_dispatch(self.db, VehicleDriver, data["driver_id"], data.get("planned_start_time"))
            driver = await self.repo.get_driver_by_id(UUID(data["driver_id"]))
            if not driver:
                raise ValueError("司机不存在")
            if driver.status != "active":
                raise ValueError(f"司机当前状态({driver.status})不可派车")

        # Check time conflict
        from datetime import datetime as dt
        planned_start = data.get("planned_start_time")
        planned_return = data.get("planned_return_time")
        if planned_start and planned_return:
            if isinstance(planned_start, str):
                planned_start = dt.fromisoformat(planned_start)
            if isinstance(planned_return, str):
                planned_return = dt.fromisoformat(planned_return)
            conflict = await self.repo.check_vehicle_conflict(
                UUID(data["vehicle_id"]), planned_start, planned_return
            )
            if conflict:
                raise ValueError("该车辆在指定时间段已有派车安排")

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
        await check_dispatch(self.db, VehicleDriver, data.get("driver_id", d.driver_id), planned_start)
        planned_return = data.get("planned_return_time") or d.planned_return_time
        if planned_start and planned_return:
            if isinstance(planned_start, str):
                from datetime import datetime as dt
                planned_start = dt.fromisoformat(planned_start)
            if isinstance(planned_return, str):
                from datetime import datetime as dt
                planned_return = dt.fromisoformat(planned_return)
            conflict = await self.repo.check_vehicle_conflict(
                vehicle_id, planned_start, planned_return, exclude_id=d.id
            )
            if conflict:
                raise ValueError("该车辆在指定时间段已有派车安排")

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

        await check_dispatch(self.db, VehicleDriver, d.driver_id, data.get("start_time"))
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
            "start_remark": data.get("start_remark"),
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
                "return_remark": data.get("arrive_remark"),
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

        now = _utc_now()
        d.actual_return_time = data.get("return_time") or now
        d.end_mileage = data.get("end_mileage")

        # 计算实际公里数
        if d.start_mileage and d.end_mileage:
            if float(d.end_mileage) < float(d.start_mileage):
                raise ValueError("收车里程不能小于出车里程")
            d.actual_distance_km = round(float(d.end_mileage) - float(d.start_mileage), 2)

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
                "return_remark": data.get("return_remark"),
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
            "start_mileage": float(t.start_mileage) if t.start_mileage else None,
            "end_mileage": float(t.end_mileage) if t.end_mileage else None,
            "distance_km": float(t.distance_km) if t.distance_km else None,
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
            "status": d.status,
            "remark": d.remark,
            "created_by": str(d.created_by) if d.created_by else None,
            "created_at": d.created_at.isoformat() if d.created_at else None,
            "updated_at": d.updated_at.isoformat() if d.updated_at else None,
        }
