"""P3 annotations never post cash, settle jobs or modify historical sources."""

from uuid import UUID, uuid4

from sqlalchemy import and_, exists, or_, select

from app.models.aerial import AerialPersonnel, AerialVehicle
from app.models.bank_ledger import BankLedgerEntry as Entry
from app.models.employee import Employee
from app.models.finance_category import FinanceCategory as C
from app.models.finance_category import FinanceCategoryAlias as Alias
from app.models.payment import Expense
from app.models.vehicle import Vehicle, VehicleDriver
from app.models.vehicle_finance import allocations as A
from app.models.vehicle_finance import people as P

VEHICLES = {"ordinary": Vehicle, "aerial": AerialVehicle}
PERSONS = {"employee": Employee, "external": AerialPersonnel, "driver": VehicleDriver}
STATES = ("available", "in_use", "maintenance", "assigned", "rented")


def entry_category_match():
    """Canonical IDs take precedence over historical labels and aliases."""
    return or_(
        Entry.category_id == C.id,
        Entry.category_id.is_(None) & (
            (Entry.category == C.name)
            | exists().where(Alias.category_id == C.id, Alias.alias == Entry.category)
        ),
    )


def eligible(kind):
    m = (VEHICLES | PERSONS)[kind]
    if kind in VEHICLES:
        return and_(m.deleted_at.is_(None), m.status.in_(STATES))
    if kind == "employee":
        return and_(
            m.deleted_at.is_(None),
            m.is_active.is_(True),
            m.employment_status == "active",
        )
    return and_(m.deleted_at.is_(None), m.status == "active", m.is_external.is_(True))


def check_rules(scope, required, link, people):
    if not link:
        if required:
            raise ValueError("请选择车辆或填写跨车待分配理由")
        return
    kind = link.get("vehicle_type")
    if scope == "none" or (kind and scope == "aerial" and kind != "aerial"):
        raise ValueError("分类与车辆不兼容，请清空或重新选择")
    if link.get("pending_reason"):
        if kind:
            raise ValueError("已选车不能同时待分配")
        return
    if not kind:
        raise ValueError("缺少车辆")
    if link.get("refund_of") and link["nature"] not in ("退款", "退费", "赔款"):
        raise ValueError("仅退款、退费或赔款可引用原流水")
    if link["nature"] in ("工资", "提成", "报销", "外聘劳务") and not any(
        p["role"] != "经办人" for p in people
    ):
        raise ValueError("人员类费用需选择收款人或成本承担人")
    if link["nature"] == "工资" and not (
        link.get("month") or (link.get("reason") or "").strip()
    ):
        raise ValueError("工资须填所属月或待核理由")
    start, end = link.get("policy_start"), link.get("policy_end")
    if bool(start) != bool(end) or (start and start > end):
        raise ValueError("保单期间无效")


async def resolve(db, name):
    if not name:
        return None
    rows = (
        await db.scalars(
            select(C)
            .outerjoin(Alias, Alias.category_id == C.id)
            .where(or_(C.name == name.strip(), Alias.alias == name.strip()))
            .distinct()
        )
    ).all()
    if len(rows) > 1:
        raise ValueError("分类歧义，请先核对")
    return rows[0] if rows else None


async def save_links(db, source, data, *, new):
    bank = isinstance(source, Entry)
    key = "entry_id" if bank else "expense_id"
    category = (
        source.category_record
        if bank and source.category_id
        else await resolve(db, source.category)
    )
    if (
        category
        and category.vehicle_scope != "none"
        and not bank
        and (new or "category" in data)
    ):
        source.category = category.name
    if bank and category and category.vehicle_scope != "none":
        source.category_record = category
        source.category_id = category.id
        source.category = category.name
    links = data.get("vehicle_allocations")
    persons = data.get("personnel_links")
    pending = (data.get("pending_reason") or "").strip() or None
    if new and not (links or persons or pending):
        check_rules(
            category.vehicle_scope if category else "none",
            bool(category and category.vehicle_required),
            None,
            [],
        )
        return
    where = A.c[key] == source.id
    old = (await db.execute(select(A).where(where))).mappings().first()
    previous = (
        (await db.execute(select(P).where(P.c[key] == source.id))).mappings().all()
    )
    if links is None and "pending_reason" not in data:
        pending = source.pending_reason
    link = links[0].copy() if links else {}
    if links is None and old:
        link = dict(
            old,
            vehicle_type="aerial" if old.aerial_id else "ordinary",
            vehicle_id=old.aerial_id or old.vehicle_id,
        )
    if pending:
        link["pending_reason"] = pending
    check_rules(
        category.vehicle_scope if category else "none",
        bool(new and category and category.vehicle_required),
        link,
        previous if persons is None else persons,
    )
    if (
        bank
        and old
        and await db.scalar(select(A.c.id).where(A.c.refund_of == source.id).limit(1))
    ) and (
        link.get("vehicle_id") != (old.vehicle_id or old.aerial_id)
        or link.get("refund_of")
    ):
        raise ValueError("已有退款引用，不能清空、更换车辆或改为退款")
    if (
        link.get("vehicle_type")
        and category
        and category.code == "finance_category_005"
        and link["nature"] != "工资"
    ):
        raise ValueError("员工工资归属须选择工资性质")
    source.pending_reason = pending
    if links is None:
        if old:
            await db.execute(A.update().where(where).values(amount=source.amount))
    else:
        values = None
        if links:
            kind = link.pop("vehicle_type")
            vid = link.pop("vehicle_id")
            column = "aerial_id" if kind == "aerial" else "vehicle_id"
            if old and old[column] == vid:
                plate, name = old.plate, old.name
            else:
                model = VEHICLES[kind]
                v = (
                    await db.execute(
                        select(model.plate_number, model.vehicle_name)
                        .where(model.id == vid, eligible(kind))
                        .with_for_update(read=True)
                    )
                ).first()
                if not v:
                    raise ValueError("车辆已停用或不存在")
                plate, name = v
            if link.get("refund_of"):
                ref = link["refund_of"]
                if ref == source.id or not await db.scalar(
                    select(Entry.id)
                    .join(A, A.c.entry_id == Entry.id)
                    .where(
                        Entry.id == ref,
                        A.c[column] == vid,
                        A.c.refund_of.is_(None),
                        Entry.direction != getattr(source, "direction", "expense"),
                    )
                    .with_for_update(read=True)
                ):
                    raise ValueError("退款仅可引用同车反向原流水")
            values = {
                key: source.id,
                column: vid,
                **link,
                "id": old.id if old else uuid4(),
                "plate": plate,
                "name": name,
                "amount": source.amount,
            }
        if values and old:
            # Keep the row identity on edits, including a change of vehicle type.
            values.setdefault("vehicle_id", None)
            values.setdefault("aerial_id", None)
            await db.execute(A.update().where(where).values(**values))
        elif values:
            await db.execute(A.insert().values(**values))
        elif old:
            await db.execute(A.delete().where(where))
    if persons is not None:
        seen = set()
        records = []
        for person in persons:
            kind, pid, role = person["kind"], person["person_id"], person["role"]
            if (kind, pid, role) in seen:
                raise ValueError("人员角色重复")
            seen.add((kind, pid, role))
            column = kind + "_id"
            name = next(
                (r.name for r in previous if r[column] == pid and r.role == role), None
            )
            if not name:
                model = PERSONS[kind]
                field = model.driver_name if kind == "driver" else model.name
                name = await db.scalar(
                    select(field)
                    .where(model.id == pid, eligible(kind))
                    .with_for_update(read=True)
                )
            if not name:
                raise ValueError("人员不存在或已停用")
            records.append(
                {key: source.id, column: pid, "role": role, "name": name, "id": uuid4()}
            )
        await db.execute(P.delete().where(P.c[key] == source.id))
        for record in records:
            await db.execute(P.insert().values(**record))
    await db.flush()


async def decorate(db, rows):
    for key, model in (("entry_id", Entry), ("expense_id", Expense)):
        grouped = {}
        for row in rows:
            if key == "entry_id" and row.get("entry_type") == "manual":
                sid = row["id"]
            elif key == "expense_id" and row.get("source_kind") == "expense":
                sid = row["source_id"]
            else:
                continue
            grouped.setdefault(UUID(str(sid)), []).append(row)
        if not grouped:
            continue
        for sid, pending in await db.execute(
            select(model.id, model.pending_reason).where(model.id.in_(grouped))
        ):
            for row in grouped[sid]:
                row.update(
                    pending_reason=pending,
                    link_state="pending" if pending else "unlinked",
                    personnel_links=[],
                    vehicle_allocations=[],
                )
        for a in (await db.execute(select(A).where(A.c[key].in_(grouped)))).mappings():
            link = {
                k: a[k]
                for k in (
                    "nature",
                    "month",
                    "reason",
                    "insurance",
                    "policy_start",
                    "policy_end",
                    "refund_of",
                    "plate",
                    "name",
                )
            }
            link.update(
                vehicle_type="aerial" if a.aerial_id else "ordinary",
                vehicle_id=str(a.aerial_id or a.vehicle_id),
                amount=float(a.amount),
            )
            for row in grouped[a[key]]:
                row.update(vehicle_allocations=[link], link_state="linked")
        for p in (await db.execute(select(P).where(P.c[key].in_(grouped)))).mappings():
            kind = next(k for k in PERSONS if p[k + "_id"])
            for row in grouped[p[key]]:
                row.setdefault("personnel_links", []).append(
                    {
                        "kind": kind,
                        "person_id": str(p[kind + "_id"]),
                        "name": p.name,
                        "role": p.role,
                    }
                )


def matches(row, f):
    link = next(iter(row.get("vehicle_allocations", [])), {})
    return (
        all(
            not f.get(k) or str(f[k]) == link.get(field)
            for k, field in (
                ("vehicle_type", "vehicle_type"),
                ("vehicle_id", "vehicle_id"),
                ("ownership_month", "month"),
            )
        )
        and (
            not f.get("person_id")
            or any(
                p["person_id"] == str(f["person_id"])
                for p in row.get("personnel_links", [])
            )
        )
        and (not f.get("link_state") or row.get("link_state") == f["link_state"])
    )


def expense_conditions(t, f):
    if not any(f.values()):
        return []
    conditions = [t.c.source_kind == "expense"]
    sid = t.c.source_id
    a = [A.c.expense_id == sid]
    if f.get("vehicle_type"):
        a.append(
            A.c.aerial_id.is_not(None)
            if f["vehicle_type"] == "aerial"
            else A.c.vehicle_id.is_not(None)
        )
    if vid := f.get("vehicle_id"):
        a.append(or_(A.c.vehicle_id == vid, A.c.aerial_id == vid))
    if month := f.get("ownership_month"):
        a.append(A.c.month == month)
    if len(a) > 1 or f.get("link_state") == "linked":
        conditions.append(exists().where(*a))
    if f.get("link_state") in ("pending", "unlinked"):
        conditions.extend(
            [
                ~exists().where(A.c.expense_id == sid),
                exists().where(
                    Expense.id == sid,
                    Expense.pending_reason.is_not(None)
                    == (f["link_state"] == "pending"),
                ),
            ]
        )
    if pid := f.get("person_id"):
        conditions.append(
            exists().where(
                P.c.expense_id == sid,
                or_(
                    P.c.employee_id == pid, P.c.external_id == pid, P.c.driver_id == pid
                ),
            )
        )
    return conditions
