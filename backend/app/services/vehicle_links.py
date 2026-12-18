"""Existing payments only. Never call the payment writer from this module."""

from datetime import date, datetime
from decimal import ROUND_DOWN, Decimal
from hashlib import sha256
from uuid import UUID, uuid4

from fastapi import HTTPException
from sqlalchemy import func, or_, select, text

from app.models.aerial import (
    AerialDailyLedger,
    AerialPersonnelExpense,
    AerialVehicleCost,
)
from app.models.bank_ledger import BankLedgerEntry as Entry
from app.models.payable import PayablePayment as P
from app.models.payment import Expense, Payment
from app.models.vehicle import (
    VehicleCertificate,
    VehicleCostAllocation,
    VehicleFuelRecord,
    VehicleIncident,
    VehicleMaintenanceRecord,
)
from app.models.vehicle_finance import allocations as A
from app.models.vehicle_links import links as L
from app.models.vehicle_links import periods

models = {
    "fuel": VehicleFuelRecord,
    "maintenance": VehicleMaintenanceRecord,
    "certificate": VehicleCertificate,
    "incident": VehicleIncident,
    "aerial": AerialVehicleCost,
    "advance": AerialPersonnelExpense,
}
active = L.c.status == "active"


def require(test, msg):
    if not test:
        raise HTTPException(409, msg)


def split(amount, start, end):
    if not start and not end:
        return []
    require(start and end and start <= end, "请确认完整受益期")
    count = (end.year - start.year) * 12 + end.month - start.month + 1
    require(count <= 120, "受益期超过120个月")
    unit = (amount / count).quantize(Decimal("0.01"), rounding=ROUND_DOWN)
    return [
        {
            "month": date(
                start.year + (start.month - 1 + i) // 12,
                (start.month - 1 + i) % 12 + 1,
                1,
            ),
            "amount": unit if i < count - 1 else amount - unit * i,
        }
        for i in range(count)
    ]


def targets(kind):
    m = models[kind]
    vehicle = (
        m.aerial_vehicle_id
        if kind == "aerial"
        else AerialDailyLedger.aerial_vehicle_id
        if kind == "advance"
        else m.vehicle_id
    )
    amount = m.fine_amount + m.repair_amount if kind == "incident" else m.amount
    state = m.review_status if kind in ("aerial", "advance") else m.status
    when = {
        "aerial": "cost_date",
        "advance": "expense_date",
        "fuel": "fuel_time",
        "maintenance": "maintenance_date",
        "certificate": "start_date",
        "incident": "incident_time",
    }[kind]
    q = select(
        m.id,
        vehicle.label("vehicle"),
        amount.label("amount"),
        state.label("state"),
        getattr(m, when).label("day"),
        m.updated_at,
    )
    if kind == "advance":
        q = q.join(AerialDailyLedger, m.ledger_id == AerialDailyLedger.id).where(
            m.reimbursement_status == "pending_reimbursement"
        )
    return q


def eligible(kind, state):
    return state in {
        "incident": ("resolved", "closed"),
        "certificate": ("active", "expired", "renewed"),
    }.get(kind, ("approved",))


def sources():
    paid = (
        select(func.coalesce(func.sum(P.amount), 0))
        .where(
            P.source_type == "expense",
            P.source_id == Expense.id,
            P.is_voided.is_(False),
        )
        .scalar_subquery()
    )
    return (
        select(
            A,
            Entry.entry_date,
            Expense.expense_no,
            Expense.expense_date,
            func.coalesce(
                Entry.amount, Expense.amount - Expense.payable_amount + paid
            ).label("paid"),
        )
        .outerjoin(Entry, A.c.entry_id == Entry.id)
        .outerjoin(Expense, A.c.expense_id == Expense.id)
        .where(
            A.c.refund_of.is_(None),
            A.c.nature.not_in(["工资", "提成", "退款", "服务收入", "退费", "外聘劳务"]),
            or_(
                (Entry.entry_type == "manual")
                & (Entry.direction == "expense")
                & ~select(Payment.id)
                .where(Payment.bank_ledger_entry_id == Entry.id)
                .exists(),
                (Expense.id.is_not(None)) & (Expense.deleted_at.is_(None)),
            ),
        )
    )


async def locked(db, model, key):
    return await db.scalar(select(model.id).where(model.id == key).with_for_update())


async def guard(db, kind, key):
    if kind in ("expense", "entry"):
        q = (
            select(L.c.id)
            .join(A, A.c.id == L.c.allocation_id)
            .where(A.c[kind + "_id"] == key)
        )
    else:
        await locked(db, models[kind], key)
        q = select(L.c.id).where(L.c[kind + "_id"] == key)
    require(not await db.scalar(q.where(active).limit(1)), "已匹配付款，请先撤销匹配")
    if kind in ("certificate", "incident", "maintenance", "fuel"):
        require(
            not await db.scalar(
                select(VehicleCostAllocation.id)
                .where(VehicleCostAllocation.source_id == key)
                .limit(1)
            ),
            "已有分摊，不可变更原费用",
        )


async def allocate(db, data):
    from app.services.aerial_profit import money

    kind = data["source_type"]
    data["amount"] = money(data["amount"])
    require(data["amount"] > 0, "费用须为正")
    data["allocation_date"] = (
        datetime.fromisoformat(data["allocation_date"])
        if data.get("allocation_date")
        else datetime.now()
    )
    if kind == "manual":
        require(not data.get("source_id"), "独立费用不能引用原单")
        data["source_id"] = uuid4()
        return
    kind = {
        "insurance": "certificate",
        "inspection": "certificate",
        "violation": "incident",
        "accident": "incident",
    }.get(kind, kind)
    require(
        kind in ("fuel", "maintenance", "incident", "certificate")
        and data.get("source_id"),
        "请选择原费用",
    )
    key = UUID(str(data["source_id"]))
    data.update(source_id=key, source_type=kind)
    row = (
        await db.execute(targets(kind).where(models[kind].id == key).with_for_update())
    ).first()
    require(
        row and row.vehicle == data["vehicle_id"] and eligible(kind, row.state),
        "原费用未确认或车辆不符",
    )
    used = await db.scalar(
        select(func.sum(VehicleCostAllocation.amount)).where(
            VehicleCostAllocation.source_id == key,
            VehicleCostAllocation.source_type == kind,
        )
    )
    require((used or 0) + data["amount"] <= row.amount, "超过原费用可分摊余额")


async def balances(db, d, write=False):
    kind = d.kind
    col = L.c[kind + "_id"]
    if write:
        src = (await db.execute(select(A).where(A.c.id == d.allocation_id))).first()
        require(src, "归属不存在")
        await locked(
            db, Entry if src.entry_id else Expense, src.entry_id or src.expense_id
        )
        await db.execute(
            select(A.c.id).where(A.c.id == d.allocation_id).with_for_update()
        )
        await locked(db, models[kind], d.target_id)
    s = (await db.execute(sources().where(A.c.id == d.allocation_id))).first()
    t = (await db.execute(targets(kind).where(models[kind].id == d.target_id))).first()
    require(s and t, "没有可匹配的归属或业务单")
    require(
        (s.aerial_id if kind in ("aerial", "advance") else s.vehicle_id) == t.vehicle,
        "车辆不一致",
    )
    require(eligible(kind, t.state), "业务单尚未审核通过")
    rows = (
        await db.execute(
            select(
                L.c.id,
                L.c.allocation_id,
                col.label("target"),
                L.c.amount,
                L.c.snapshot["result"]["source_paid"].as_string().label("paid_before"),
            )
            .where(active, or_(L.c.allocation_id == s.id, col == t.id))
            .order_by(L.c.id)
        )
    ).all()
    left = min(s.amount, s.paid) - sum(
        r.amount for r in rows if r.allocation_id == s.id
    )
    right = t.amount - sum(r.amount for r in rows if r.target == t.id)
    amount = Decimal(d.amount)
    require(amount <= min(left, right), "超出付款或业务单剩余金额")
    # An expense can receive subsequent payments. Only the increment can
    # fund a second match against the same detail.
    prior = [
        Decimal(r.paid_before)
        for r in rows
        if r.target == t.id and r.allocation_id == s.id
    ]
    if prior:
        require(
            s.expense_id and amount <= s.paid - max(prior), "同一凭证和业务单已匹配"
        )

    if d.start or d.end:
        require(
            kind in ("certificate", "aerial") and amount == right == t.amount,
            "周期分摊须一次匹配整笔保单",
        )
        if kind == "certificate":
            certificate = await db.get(VehicleCertificate, t.id)
            require(
                certificate.certificate_type
                in ("compulsory_insurance", "commercial_insurance"),
                "仅保险证照可分期",
            )
        if kind == "aerial":
            cost = await db.get(AerialVehicleCost, t.id)
            require(
                cost.cost_type == "insurance" and not cost.ledger_id, "仅独立保险可分期"
            )
    schedule = split(amount, d.start, d.end)
    similar = await db.scalars(
        select(A.c.id)
        .where(
            A.c.id != s.id,
            A.c.amount == s.amount,
            (A.c.aerial_id if s.aerial_id else A.c.vehicle_id) == t.vehicle,
            A.c.id.in_(sources().with_only_columns(A.c.id, maintain_column_froms=True)),
        )
        .order_by(A.c.id)
    )
    candidates = [str(key) for key in similar]
    version = sha256(
        str((s, t, rows, d.amount, d.start, d.end, candidates)).encode()
    ).hexdigest()
    return {
        "similar": candidates,
        "source_paid": str(s.paid),
        "source_id": str(s.entry_id or s.expense_id),
        "source_type": "manual" if s.entry_id else "expense",
        "plate": s.plate,
        "source_remaining": str(left - amount),
        "target_remaining": str(right - amount),
        "source_available": str(left),
        "target_available": str(right),
        "version": version,
        "related": [str(r.id) for r in rows],
        "periods": [
            {"month": str(x["month"]), "amount": str(x["amount"])} for x in schedule
        ],
    }


async def mutex(db, key):
    await db.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:key,0))"),
        {"key": str(key)},
    )


async def match(db, d, user):
    await mutex(db, d.request_id)
    payload = d.model_dump(mode="json")
    old = (await db.execute(select(L).where(L.c.request_id == d.request_id))).first()
    if old:
        require(
            old.created_by == user and old.snapshot["request"] == payload,
            "重复请求参数不一致",
        )
        return old.snapshot["result"]
    result = await balances(db, d, True)
    require(result["version"] == d.version, "余额已变化，请重新预览")
    key = uuid4()
    result.update(id=str(key), status="active", version=1)
    await db.execute(
        L.insert().values(
            id=key,
            allocation_id=d.allocation_id,
            **{d.kind + "_id": d.target_id},
            amount=Decimal(d.amount),
            version=1,
            status="active",
            created_by=user,
            direction="expense",
            request_id=d.request_id,
            reason=d.reason,
            snapshot={"request": payload, "result": result},
        )
    )
    for p in result["periods"]:
        await db.execute(
            periods.insert().values(
                id=uuid4(),
                link_id=key,
                amount=Decimal(p["amount"]),
                month=date.fromisoformat(p["month"]),
            )
        )
    if d.kind == "advance" and Decimal(result["target_remaining"]) == 0:
        await reimbursement(db, d.target_id, user)
    return result


async def reimbursement(db, key, user):
    from sqlalchemy import update

    await db.execute(
        update(AerialPersonnelExpense)
        .where(AerialPersonnelExpense.id == key)
        .values(
            reimbursement_status="reimbursed" if user else "pending_reimbursement",
            reimbursed_at=datetime.now() if user else None,
            reimbursed_by=user,
        )
    )


async def void(db, key, d, user):
    await mutex(db, d.request_id)
    row = (await db.execute(select(L).where(L.c.id == key).with_for_update())).first()
    require(row, "匹配记录不存在")
    result = {"id": str(key), "status": "void", "version": 2}
    if row.void_request_id == d.request_id:
        require(
            row.void_by == user and row.void_reason == d.reason, "重复请求参数不一致"
        )
        return result
    require(row.status == "active" and row.version == d.version, "记录已撤销")
    require(
        not await db.scalar(select(L.c.id).where(L.c.void_request_id == d.request_id)),
        "撤销请求已使用",
    )
    req = row.snapshot["request"]
    await locked(db, models[req["kind"]], UUID(req["target_id"]))
    if row.advance_id:
        await reimbursement(db, row.advance_id, None)
    await db.execute(
        L.update()
        .where(L.c.id == key)
        .values(
            status="void",
            version=2,
            void_reason=d.reason,
            void_request_id=d.request_id,
            void_by=user,
            void_at=func.now(),
            allocation_id=None,
            **{req["kind"] + "_id": None},
        )
    )
    return result


async def annotate(db, kind, items):
    """Page-level balances, without revealing counterparties or account IDs."""
    if not items:
        return items
    ids = [UUID(str(r["id"])) for r in items]
    key = L.c[kind + "_id"]
    paid = dict(
        (
            await db.execute(
                select(key, func.sum(L.c.amount))
                .where(active, key.in_(ids))
                .group_by(key)
            )
        ).all()
    )
    allocated = {}
    if kind not in ("aerial", "advance"):
        c = VehicleCostAllocation
        allocated = dict(
            (
                await db.execute(
                    select(c.source_id, func.sum(c.amount))
                    .where(c.source_type == kind, c.source_id.in_(ids))
                    .group_by(c.source_id)
                )
            ).all()
        )
    for row, id_ in zip(items, ids, strict=True):
        amount = Decimal(str(row.get("amount") or 0))
        if kind == "incident":
            amount = sum(
                Decimal(str(row.get(k) or 0)) for k in ("fine_amount", "repair_amount")
            )
        used = paid.get(id_, Decimal(0))
        valid = eligible(kind, row.get("review_status", row.get("status")))
        closed = row.get("reimbursement_status") == "reimbursed"
        row.update(
            source_kind=kind,
            matched_amount=f"{used:.2f}",
            matchable_balance=f"{amount - used if valid and not closed else 0:.2f}",
            allocated_amount=f"{allocated.get(id_, 0):.2f}",
        )
    return items


async def monthly_costs(db, year_month):
    """Replace a confirmed policy by its schedule only while its match is active."""
    from sqlalchemy import case

    c = AerialVehicleCost
    schedule = L.join(periods, L.c.id == periods.c.link_id)
    pending = c.review_status == "pending"
    approved = c.review_status == "approved"
    scheduled = (
        select(L.c.aerial_id)
        .select_from(schedule)
        .where(active, L.c.aerial_id.is_not(None))
    )
    ordinary = select(
        c.cost_type,
        c.cost_date.label("day"),
        case((approved, c.amount), else_=0).label("total"),
        case((pending, c.amount), else_=0).label("pending"),
        case((approved & c.ledger_id.is_(None), c.amount), else_=0).label(
            "independent"
        ),
    ).where((pending | approved), c.id.not_in(scheduled))
    monthly = (
        select(c.cost_type, periods.c.month, periods.c.amount, 0, periods.c.amount)
        .select_from(schedule.join(c, L.c.aerial_id == c.id))
        .where(active, approved)
    )
    rows = ordinary.union_all(monthly).subquery()
    q = select(
        rows.c.cost_type,
        func.sum(rows.c.total),
        func.sum(rows.c.pending),
        func.sum(rows.c.independent),
    ).group_by(rows.c.cost_type)
    if year_month:
        q = q.where(func.to_char(rows.c.day, "YYYY-MM") == year_month)
    return [
        {
            "cost_type": r[0],
            "total": float(r[1]),
            "pending": float(r[2]),
            "independent": float(r[3]),
        }
        for r in await db.execute(q)
    ]


def certificate_cost_rows():
    """Use benefit months instead of the original posting month for scheduled policies."""
    c = VehicleCertificate
    schedule = L.join(periods, L.c.id == periods.c.link_id)
    scheduled = (
        select(L.c.certificate_id)
        .select_from(schedule)
        .where(active, L.c.certificate_id.is_not(None))
    )
    ordinary = select(c.vehicle_id, c.certificate_type, c.created_at, c.amount).where(
        c.id.not_in(scheduled), c.status != "cancelled"
    )
    monthly = (
        select(c.vehicle_id, c.certificate_type, periods.c.month, periods.c.amount)
        .select_from(schedule.join(c, L.c.certificate_id == c.id))
        .where(active)
    )
    return ordinary.union_all(monthly).subquery("certificate_costs").c
