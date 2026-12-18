from datetime import date
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select

from app.core.database import get_db
from app.core.permissions import require_all_permissions, user_has_permission
from app.models.aerial import AerialVehicle
from app.models.vehicle import Vehicle
from app.schemas.common import success
from app.services import vehicle_links as v
from app.services.aerial_service import AerialService

router = APIRouter(prefix="/finance/vehicle-links", tags=["车辆付款匹配"])
read = ("company_account:read", "company_account:ledger_read", "expense:read")
db_dep = Depends(get_db)
reader = Depends(require_all_permissions(*read))
writer = Depends(
    require_all_permissions(*read, "company_account:ledger_create", "expense:update")
)
reviewer = Depends(require_all_permissions("aerial:finance", "resource_center:read"))


class Preview(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    kind: Literal["aerial", "advance", "fuel", "maintenance", "certificate", "incident"]
    allocation_id: UUID
    target_id: UUID
    mode: Literal["existing"] = "existing"
    amount: str = Field(
        pattern=r"^(?:[1-9]\d{0,11}(?:\.\d{1,2})?|0\.(?:[1-9]\d?|0[1-9]))$"
    )
    start: date | None = None
    end: date | None = None


class Match(Preview):
    request_id: UUID
    reason: str = Field(min_length=1, max_length=250)
    version: str


class Void(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    version: Literal[1]
    request_id: UUID
    reason: str = Field(min_length=1, max_length=250)


def allowed(user, kind, write=False):
    aerial = kind in ("aerial", "advance")
    permission = (
        ("aerial:finance" if aerial else "vehicle:update")
        if write
        else ("aerial:read" if aerial else "vehicle:read")
    )
    return user_has_permission(user, "resource_center:read") and user_has_permission(
        user, permission
    )


def check(user, kind, write=False):
    if not allowed(user, kind) or not allowed(user, kind, write):
        raise HTTPException(403, "无业务单权限")


@router.get("")
async def board(db=db_dep, user=reader):
    records = (await db.execute(select(v.L).where(v.active))).all()
    by_source = {}
    by_target = {}
    for row in records:
        by_source[row.allocation_id] = by_source.get(row.allocation_id, 0) + row.amount
        req = row.snapshot["request"]
        key = (req["kind"], UUID(req["target_id"]))
        by_target[key] = by_target.get(key, 0) + row.amount
    payments = []

    plates = {}
    for kind, model in (("aerial", AerialVehicle), ("fuel", Vehicle)):
        if allowed(user, kind):
            plates.update(
                (await db.execute(select(model.id, model.plate_number))).all()
            )
    items = []
    journal = []
    for s in (await db.execute(v.sources())).all():
        if not allowed(user, "aerial" if s.aerial_id else "fuel"):
            continue
        used = by_source.get(s.id, 0)
        payments.append(
            {
                "id": s.id,
                "vehicle": s.aerial_id or s.vehicle_id,
                "plate": s.plate,
                "nature": s.nature,
                "no": s.expense_no or str(s.entry_id),
                "day": s.entry_date or s.expense_date,
                "amount": str(s.amount),
                "paid": str(s.paid),
                "left": str(min(s.paid, s.amount) - used),
            }
        )
    for kind in v.models:
        if not allowed(user, kind):
            continue
        for t in (await db.execute(v.targets(kind))).all():
            used = by_target.get((kind, t.id), 0)
            items.append(
                {
                    "id": t.id,
                    "kind": kind,
                    "vehicle": t.vehicle,
                    "plate": plates.get(t.vehicle),
                    "state": t.state,
                    "day": t.day,
                    "amount": str(t.amount),
                    "paid": str(used),
                    "left": str(t.amount - used),
                    "eligible": v.eligible(kind, t.state),
                    "writable": allowed(user, kind, True),
                }
            )
    for r in records:
        req = r.snapshot["request"]
        if allowed(user, req["kind"]):
            journal.append(
                {
                    "id": r.id,
                    "kind": req["kind"],
                    "target": req["target_id"],
                    "source": r.allocation_id,
                    "amount": str(r.amount),
                    "reason": r.reason,
                    "periods": r.snapshot["result"]["periods"],
                    "writable": allowed(user, req["kind"], True),
                }
            )
    return success({"payments": payments, "items": items, "journal": journal})


@router.post("/preview")
async def preview(data: Preview, db=db_dep, user=reader):
    check(user, data.kind)
    return success(await v.balances(db, data))


@router.post("")
async def match(data: Match, db=db_dep, user=writer):
    check(user, data.kind, True)
    return success(await v.match(db, data, user.id))


@router.post("/{key}/void")
async def void(key: UUID, data: Void, db=db_dep, user=writer):
    snap = await db.scalar(select(v.L.c.snapshot).where(v.L.c.id == key))
    if not snap:
        raise HTTPException(404, "匹配记录不存在")
    check(user, snap["request"]["kind"], True)
    return success(await v.void(db, key, data, user.id))


@router.post("/{kind}/{key}/review")
async def review(
    kind: Literal["aerial", "advance"],
    key: UUID,
    status: Literal["approved", "rejected"],
    db=db_dep,
    user=reviewer,
):
    return success(await AerialService(db, user).review_detail(kind, key, status))
