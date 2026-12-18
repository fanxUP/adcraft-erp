from datetime import date
from typing import Literal
from uuid import NAMESPACE_URL, UUID, uuid4, uuid5

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select

from app.core.database import get_db
from app.core.deps import get_current_user
from app.core.permissions import require_permission, user_has_permission
from app.models.employee import VehicleAssignment
from app.models.operation_log import OperationLog
from app.schemas.common import success
from app.services import vehicle_people as service

router = APIRouter(tags=["车辆任职"])
path = "/employee-vehicle-assignments"
database = Depends(get_db)
reader = Depends(get_current_user)
manager = Depends(require_permission("employee:manage"))


class Change(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    request_id: UUID = Field(default_factory=uuid4)
    reason: str = Field(min_length=1, max_length=128)


class Assignment(Change):
    model_config = ConfigDict(extra="forbid")
    employee_id: UUID
    vehicle_id: UUID | None = None
    aerial_vehicle_id: UUID | None = None
    start_date: date
    end_date: date | None = None
    role: Literal["driver", "operator", "assistant"]
    is_default: bool = False


class EndAssignment(Change):
    expected_version: int
    model_config = ConfigDict(extra="forbid")
    end_date: date


def check_read(user, *scopes):
    if user_has_permission(user, "employee:read"):
        return
    if user_has_permission(user, "resource_center:read") and any(
        user_has_permission(user, s) for s in scopes
    ):
        return
    raise HTTPException(403, "无权查询车辆人员")


@router.get("/employees/vehicle-options")
async def options(
    keyword: str = Query("", max_length=64),
    db=database,
    user=reader,
):
    check_read(
        user, "vehicle:create", "vehicle:update", "aerial:create", "aerial:update"
    )
    return success(await service.options(db, keyword.strip()))


@router.get(path)
async def history(
    employee_id: UUID | None = None,
    vehicle_id: UUID | None = None,
    aerial_vehicle_id: UUID | None = None,
    effective_date: date | None = None,
    db=database,
    user=reader,
):
    if vehicle_id and aerial_vehicle_id:
        raise HTTPException(422, "只能指定一种车辆")
    scope = (
        ("vehicle:read",)
        if vehicle_id
        else ("aerial:read",)
        if aerial_vehicle_id
        else ()
    )
    check_read(user, *scope)
    return success(
        await service.history(
            db, employee_id, vehicle_id, aerial_vehicle_id, effective_date
        )
    )


@router.post(path)
async def create(
    body: Assignment,
    db=database,
    user=manager,
):
    from app.api.employees import check_employee_target

    await check_employee_target(body.employee_id, db, user)
    audit, prior = await replay(db, user, body, None)
    if prior:
        return prior
    try:
        target = await service.assign(
            db,
            dict(body.model_dump(exclude={"request_id", "reason"}), created_by=user.id),
        )
    except ValueError as exc:
        raise HTTPException(409 if "重叠" in str(exc) else 422, str(exc)) from exc
    return await record(db, user, body, audit, target, 1, None)


@router.patch(path + "/{assignment_id}")
async def end(
    assignment_id: UUID,
    body: EndAssignment,
    db=database,
    user=manager,
):
    from app.api.employees import check_employee_target

    audit, prior = await replay(db, user, body, assignment_id)
    if prior:
        return prior
    a = await db.scalar(
        select(VehicleAssignment)
        .where(VehicleAssignment.id == assignment_id)
        .with_for_update()
    )
    if not a:
        raise HTTPException(404, "任职不存在")
    await check_employee_target(a.employee_id, db, user)
    if a.version != body.expected_version:
        raise HTTPException(409, "任职已变更，请刷新")
    if (
        a.cancelled
        or body.end_date < a.start_date
        or (a.end_date and body.end_date > a.end_date)
    ):
        raise HTTPException(422, "结束日期只能缩短原任职期间")
    before = {"end_date": str(a.end_date) if a.end_date else None, "version": a.version}
    a.end_date = body.end_date
    a.version += 1
    await db.flush()
    return await record(db, user, body, audit, a.id, a.version, before)


async def replay(db, user, body, target):
    audit = uuid5(NAMESPACE_URL, "vehicle-assignment/" + str(body.request_id))
    await db.execute(select(func.pg_advisory_xact_lock(audit.int % (2**63))))
    log = await db.get(OperationLog, audit)
    if not log:
        return audit, None
    if (
        log.user_id != user.id
        or log.after_data["request"] != body.model_dump(mode="json")
        or (target and target != log.object_id)
    ):
        raise HTTPException(409, "请求编号已用于其他操作")
    return audit, success(log.after_data["result"])


async def record(db, user, body, audit, target, version, before):
    result = {"id": str(target), "version": version, "audit_id": str(audit)}
    db.add(
        OperationLog(
            id=audit,
            created_at=func.now(),
            user_id=user.id,
            user_name=user.real_name,
            object_type="employee_vehicle_assignment",
            object_id=target,
            action="end" if before else "create",
            before_data=before,
            after_data={"request": body.model_dump(mode="json"), "result": result},
        )
    )
    await db.flush()
    return success(result)
