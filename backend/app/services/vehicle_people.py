"""Personnel links and inclusive assignment periods. Serialize changes per employee."""

from datetime import date, timedelta
from uuid import UUID

from sqlalchemy import func, or_, select, update

from app.models.aerial import AerialVehicle
from app.models.employee import Employee as E
from app.models.employee import VehicleAssignment as A
from app.models.vehicle import Vehicle, VehicleDriver
from app.services.attendance_summary_service import business_today


def eligible(day):
    return (
        E.deleted_at.is_(None),
        E.is_active.is_(True),
        E.employment_status == "active",
        or_(E.resignation_date.is_(None), E.resignation_date > day),
    )


async def options(db, keyword):
    q = select(E.id, E.name, E.employee_no).where(*eligible(business_today()))
    if keyword:
        q = q.where(
            E.name.icontains(keyword, autoescape=True)
            | E.employee_no.icontains(keyword, autoescape=True)
        )
    return [
        dict(r)
        for r in (await db.execute(q.order_by(E.employee_no).limit(50))).mappings()
    ]


async def active(db, eid, day=None):
    row = await db.scalar(
        select(E.id)
        .where(E.id == eid, *eligible(max(day or business_today(), business_today())))
        .with_for_update()
    )
    if not row:
        raise ValueError("员工不存在或已离职、停用")


async def bind(db, model, data, obj=None, user=None):
    field = "hr_employee_id" if model is VehicleDriver else "employee_id"
    for key in ("hr_employee_id", "employee", "deleted_at", "id"):
        data.pop(key, None)
    old = getattr(obj, field, None)
    if obj and not {"employee_id", "is_external"}.intersection(data):
        return
    if obj:
        snapshot = (
            await db.execute(
                select(getattr(model, field), model.is_external)
                .where(model.id == obj.id, model.deleted_at.is_(None))
                .with_for_update()
            )
        ).first()
        if not snapshot or tuple(snapshot) != (old, obj.is_external):
            raise ValueError("绑定状态已变更，请刷新")
    external = data.get("is_external", getattr(obj, "is_external", False))
    if type(external) is not bool:
        raise ValueError("请指定是否外协")
    raw = data.pop("employee_id", old)
    eid = UUID(str(raw)) if raw else None
    if external and eid:
        raise ValueError("外协人员不能绑定员工")
    if old and old != eid:
        raise ValueError("已绑定员工不可直接更换，请保留历史档案")
    if not external and not eid and (not obj or obj.is_external):
        raise ValueError("内部人员必须选择员工")
    if eid and eid != old:
        if user:
            from fastapi import HTTPException

            from app.core.permissions import user_has_permission

            if not user_has_permission(user, "employee:manage"):
                raise HTTPException(403, "绑定员工需要人事管理权限")
        await active(db, eid)
        if await db.scalar(
            select(model.id).where(
                getattr(model, field) == eid, model.deleted_at.is_(None)
            )
        ):
            raise ValueError("该员工已绑定同类档案")
    data[field] = eid
    return bool(eid and eid != old)


async def check_dispatch(db, model, pid, when=None):
    if not pid:
        return
    field = model.hr_employee_id if model is VehicleDriver else model.employee_id
    row = (
        await db.execute(
            select(field, model.status).where(
                model.id == UUID(str(pid)), model.deleted_at.is_(None)
            )
        )
    ).first()
    if not row or row[1] != "active":
        raise ValueError("业务人员不存在或已停用")
    if row[0]:
        await active(db, row[0], date.fromisoformat(str(when)[:10]) if when else None)


async def history(
    db, employee_id=None, vehicle_id=None, aerial_vehicle_id=None, effective_date=None
):
    q = (
        select(A, E.name, Vehicle.plate_number, AerialVehicle.plate_number)
        .join(E, E.id == A.employee_id)
        .outerjoin(Vehicle, Vehicle.id == A.vehicle_id)
        .outerjoin(AerialVehicle, AerialVehicle.id == A.aerial_vehicle_id)
    )
    for col, val in (
        (A.employee_id, employee_id),
        (A.vehicle_id, vehicle_id),
        (A.aerial_vehicle_id, aerial_vehicle_id),
    ):
        if val:
            q = q.where(col == val)
    if effective_date:
        q = q.where(
            ~A.cancelled,
            A.start_date <= effective_date,
            or_(A.end_date.is_(None), A.end_date >= effective_date),
        )
    return [
        dict(
            **{
                k: getattr(a, k)
                for k in (
                    "id",
                    "employee_id",
                    "vehicle_id",
                    "aerial_vehicle_id",
                    "role",
                    "start_date",
                    "end_date",
                    "is_default",
                    "cancelled",
                    "version",
                )
            },
            name=name,
            plate_number=v or av,
        )
        for a, name, v, av in await db.execute(q.order_by(A.start_date.desc(), A.id))
    ]


async def assign(db, values):
    a = A(**values)
    if bool(a.vehicle_id) == bool(a.aerial_vehicle_id) or (
        a.end_date and a.end_date < a.start_date
    ):
        raise ValueError("请选择一辆车及有效任职期间")
    await active(db, a.employee_id, a.end_date or a.start_date)
    leaving = await db.scalar(select(E.resignation_date).where(E.id == a.employee_id))
    if leaving and not a.end_date:
        a.end_date = leaving - timedelta(days=1)
    model, field, vid = (
        (Vehicle, A.vehicle_id, a.vehicle_id)
        if a.vehicle_id
        else (AerialVehicle, A.aerial_vehicle_id, a.aerial_vehicle_id)
    )
    if not await db.scalar(
        select(model.id).where(
            model.id == vid,
            model.deleted_at.is_(None),
            model.status.not_in(["disabled", "scrapped"]),
        )
    ):
        raise ValueError("车辆不存在或已停用")
    if await db.scalar(
        select(A.id).where(
            A.employee_id == a.employee_id,
            field == vid,
            A.role == a.role,
            ~A.cancelled,
            A.start_date <= (a.end_date or date.max),
            or_(A.end_date.is_(None), A.end_date >= a.start_date),
        )
    ):
        raise ValueError("同车同角色任职期间重叠")
    db.add(a)
    await db.flush()
    return a.id


async def close_assignments(db, eid, day):
    q = update(A).where(
        A.employee_id == eid, ~A.cancelled, or_(A.end_date.is_(None), A.end_date >= day)
    )
    await db.execute(
        q.where(A.start_date >= day).values(
            cancelled=True,
            version=A.version + 1,
            cancelled_at=func.now(),
            cancellation_reason="离职、停用或删除员工",
        )
    )
    await db.execute(
        q.where(A.start_date < day).values(
            end_date=day - timedelta(days=1), version=A.version + 1
        )
    )
