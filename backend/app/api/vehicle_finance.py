"""Minimal directory projections and read-only reconciliation."""

from datetime import date
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from sqlalchemy import literal, or_, select, union_all

from app.core.database import get_db
from app.core.permissions import PERM_COMPANY_ACCOUNT_LEDGER_CREATE as CREATE
from app.core.permissions import PERM_COMPANY_ACCOUNT_LEDGER_READ as READ
from app.core.permissions import (
    require_all_permissions,
    require_any_permission,
    require_permission,
    user_has_permission,
)
from app.schemas.common import success
from app.services import vehicle_finance as vf
from app.services.bank_ledger_service import BankLedgerService

router = APIRouter(tags=["Finance ownership"])
directory = require_any_permission(
    READ, CREATE, "expense:read", "expense:create", "expense:update"
)

db_dependency = Depends(get_db)
directory_dependency = Depends(directory)
ledger_dependency = Depends(require_permission(READ))
history_dependency = Depends(
    require_all_permissions(READ, "company_account:read", "expense:read")
)


@router.get("/company-accounts/ledger-options/vehicles")
@router.get("/company-accounts/ledger-options/personnel")
async def options(
    request: Request,
    keyword: str = "",
    category_id: UUID | None = None,
    direction: Literal["income", "expense"] | None = None,
    business_date: date | None = None,
    page: int = Query(1, ge=1),
    db=db_dependency,
    user=directory_dependency,
):
    vehicles = request.url.path.endswith("/vehicles")
    scope = (
        await db.scalar(select(vf.C.vehicle_scope).where(vf.C.id == category_id))
        if vehicles and category_id
        else "both"
    )
    queries = []
    for kind, m in (vf.VEHICLES if vehicles else vf.PERSONS).items():
        if vehicles and scope not in ("both", kind):
            continue
        name = (
            m.vehicle_name
            if vehicles
            else (m.driver_name if kind == "driver" else m.name)
        )
        cols = [literal(kind).label("kind"), m.id, name.label("name")]
        fields = [name]
        if vehicles:
            cols.extend([m.plate_number.label("plate"), m.brand_model, m.status])
            fields.extend([m.plate_number, m.brand_model])
        queries.append(
            select(*cols).where(
                vf.eligible(kind),
                or_(*(field.ilike("%" + keyword.strip() + "%") for field in fields)),
            )
        )
    if not queries:
        return success([])
    t = union_all(*queries).subquery()
    return success(
        [
            dict(r)
            for r in (
                await db.execute(
                    select(t)
                    .order_by(t.c.kind, t.c.name, t.c.id)
                    .offset((page - 1) * 50)
                    .limit(50)
                )
            ).mappings()
        ]
    )


@router.get("/finance/vehicle-allocations")
async def records(
    vehicle_id: UUID | None = None,
    person_id: UUID | None = None,
    page: int = Query(1, ge=1),
    db=db_dependency,
    user=history_dependency,
):
    if person_id and not user_has_permission(user, "salary:read"):
        raise HTTPException(403, "查看员工财务记录需要薪资读取权限")
    if not (vehicle_id or person_id):
        raise HTTPException(422, "请选择车辆或人员")
    return success(
        await BankLedgerService(db, user).search_ledgers(
            page, 50, filters={"vehicle_id": vehicle_id, "person_id": person_id}
        )
    )


@router.get("/finance/reconciliation/candidates")
async def candidates(db=db_dependency, user=ledger_dependency):
    E, C = vf.Entry, vf.C
    # A stale text label must not override a canonical foreign key.
    query = (
        select(
            E.id,
            E.entry_date,
            E.account_id,
            E.amount,
            E.direction,
            E.category,
            E.updated_at,
            C.vehicle_scope,
            C.name,
        )
        .join(C, vf.entry_category_match())
        .where(E.entry_type == "manual", C.vehicle_required.is_(True))
        .order_by(E.entry_date, E.id)
    )
    rows = {}
    vehicles = {}
    for kind, m in vf.VEHICLES.items():
        vehicles[kind] = [
            dict(v)
            for v in (
                await db.execute(
                    select(m.id, m.plate_number)
                    .where(vf.eligible(kind))
                    .order_by(m.plate_number)
                )
            ).mappings()
        ]
    for r in (await db.execute(query)).mappings():
        if r.id in rows:
            rows[r.id].update(conflict=True, options=[])
            continue
        choices = vehicles["aerial"] + (
            vehicles["ordinary"] if r.vehicle_scope == "both" else []
        )
        rows[r.id] = dict(r, entry_type="manual", options=choices, conflict=False)
    result = list(rows.values())
    await vf.decorate(db, result)
    for row in result:
        row["state"] = (
            "已完成"
            if row["vehicle_allocations"]
            else "部分匹配"
            if row["personnel_links"]
            else "候选冲突"
            if row["conflict"] or len(row["options"]) > 1
            else "待关联"
        )
    return success(result)
