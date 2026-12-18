"""Payroll payment claims and immutable labor-cost allocations."""

from __future__ import annotations

from datetime import date, datetime
from decimal import Decimal, ROUND_DOWN, ROUND_HALF_UP
from uuid import UUID, uuid4

from sqlalchemy import and_, exists, func, literal, or_, select, union_all
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.aerial import AerialVehicle
from app.models.bank_ledger import BankLedgerEntry
from app.models.customer import Customer  # noqa: F401 — register VehicleUseRequest target
from app.models.employee import Employee
from app.models.finance_category import FinanceCategory  # noqa: F401 — register BankLedgerEntry.category_record target
from app.models.payable import PayablePayment
from app.models.salary import SalaryRecord
from app.models.task import Attachment  # noqa: F401 — register Vehicle.attachments target
from app.models.salary_accounting import (
    SalaryCostAllocation,
    SalaryCostAllocationBatch,
    SalaryPaymentClaim,
)
from app.models.vehicle import Vehicle
from app.models.vehicle_finance import people as FinancePersonnelLinks

CENT = Decimal("0.01")
ZERO = Decimal("0.00")
COMPONENT_FIELDS = {
    "base_salary": "base_salary",
    "overtime_pay": "overtime_pay",
    "bonus": "bonus",
    "commission": "commission",
    "subsidy": "subsidy",
    "net_salary": "net_salary",
}
COMPONENT_LABELS = {
    "base_salary": "基本工资",
    "overtime_pay": "加班费",
    "bonus": "奖金",
    "commission": "提成",
    "subsidy": "补贴",
    "net_salary": "实发合计",
}


def money(value) -> Decimal:
    result = Decimal(str(value or 0))
    if not result.is_finite():
        raise ValueError("金额必须为有限数值")
    return result.quantize(CENT, rounding=ROUND_HALF_UP)


def _positive_weights(weights, label: str) -> list[Decimal]:
    result = [Decimal(str(value)) for value in weights]
    if not result or any(not value.is_finite() or value <= 0 for value in result):
        raise ValueError(f"{label}必须大于0")
    return result


def _split(total: Decimal, weights: list[Decimal], *, round_down: bool) -> list[Decimal]:
    total = money(total)
    if total <= ZERO:
        raise ValueError("可分摊金额必须大于0")
    divisor = sum(weights, Decimal("0"))
    rounding = ROUND_DOWN if round_down else ROUND_HALF_UP
    pieces = [
        (total * weight / divisor).quantize(CENT, rounding=rounding)
        for weight in weights[:-1]
    ]
    pieces.append(total - sum(pieces, ZERO))
    return pieces


def apportion_by_percentage(total: Decimal, percentages) -> list[Decimal]:
    """Split the selected percentage of a component, preserving every cent."""

    weights = _positive_weights(percentages, "分摊比例")
    if sum(weights, Decimal("0")) > Decimal("100"):
        raise ValueError("分摊比例合计不能超过100%")
    total = money(total)
    allocated_total = (total * sum(weights, Decimal("0")) / Decimal("100")).quantize(
        CENT, rounding=ROUND_DOWN
    )
    if allocated_total <= ZERO:
        raise ValueError("分摊比例对应金额不足1分")
    return _split(allocated_total, weights, round_down=False)


def apportion_by_hours(total: Decimal, hours) -> list[Decimal]:
    """Split all of a component in proportion to positive recorded hours."""

    weights = _positive_weights(hours, "工时")
    return _split(money(total), weights, round_down=True)


def validate_manual_allocations(total: Decimal, amounts) -> list[Decimal]:
    """Normalize explicit amounts and ensure they do not exceed one component."""

    result = [money(value) for value in amounts]
    if not result or any(value <= ZERO for value in result):
        raise ValueError("手工分摊金额必须大于0")
    if sum(result, ZERO) > money(total):
        raise ValueError("分摊金额超过该工资组件金额")
    return result


def available_salary_amount(total: Decimal, claimed: Decimal, paid: Decimal) -> Decimal:
    """Return the remaining amount after historical claims and new payroll payments."""

    total, claimed, paid = money(total), money(claimed), money(paid)
    if min(total, claimed, paid) < ZERO:
        raise ValueError("工资金额或付款金额不能为负数")
    if claimed + paid > total:
        raise ValueError("工资付款与历史认领合计超过工资可付余额")
    return total - claimed - paid


def _normalized_name(value: str | None) -> str:
    return "".join((value or "").casefold().split())


def _parse_payment_day(value: str | datetime | date | None) -> datetime | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        return value.replace(tzinfo=None)
    if isinstance(value, date):
        return datetime.combine(value, datetime.min.time())
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    return parsed.replace(tzinfo=None)


class SalaryAccountingService:
    def __init__(self, db: AsyncSession):
        self.db = db

    async def _salary(self, salary_id: UUID, *, lock: bool = False):
        query = select(SalaryRecord).where(SalaryRecord.id == salary_id)
        if lock:
            query = query.with_for_update()
        return (await self.db.execute(query)).scalar_one_or_none()

    async def _employee(self, employee_id: UUID):
        return await self.db.scalar(select(Employee).where(Employee.id == employee_id))

    async def _payable_data(self, record: SalaryRecord) -> dict | None:
        if not record.expense_id:
            return None
        from app.services.payable_service import PayableService

        data = await PayableService(self.db).get_payable("expense", record.expense_id)
        if data is None:
            raise ValueError("工资关联支出不存在，请核查后再操作")
        return data

    async def _claim_totals(self, salary_id: UUID) -> Decimal:
        result = await self.db.scalar(
            select(func.coalesce(func.sum(SalaryPaymentClaim.amount), 0)).where(
                SalaryPaymentClaim.salary_record_id == salary_id,
                SalaryPaymentClaim.is_voided.is_(False),
            )
        )
        return money(result)

    @staticmethod
    def _active_payments(payable_data: dict | None) -> list[dict]:
        if not payable_data:
            return []
        return [payment for payment in payable_data.get("payments", []) if not payment.get("is_voided")]

    async def payment_summary(self, record: SalaryRecord | None) -> dict:
        if record is None:
            return {"status": None, "paid_amount": ZERO, "remaining_amount": ZERO, "paid_at": None}
        claimed = await self._claim_totals(record.id)
        payable_data = await self._payable_data(record)
        active_payments = self._active_payments(payable_data)
        actual_paid = sum((money(item.get("amount")) for item in active_payments), ZERO)
        legacy_paid = (
            record.payment_status == "paid"
            and not record.expense_id
            and claimed == ZERO
            and not (record.snapshot or {}).get("payment_claims_managed")
        )
        if legacy_paid:
            paid = money(record.net_salary)
        else:
            paid = available_salary_amount(record.net_salary, claimed, actual_paid)
            paid = money(record.net_salary) - paid
        remaining = money(record.net_salary) - paid
        if remaining < ZERO:
            raise ValueError("工资付款与历史认领合计超过工资金额，请先核查")
        if remaining == ZERO and money(record.net_salary) > ZERO:
            status = "paid"
        elif paid > ZERO:
            status = "partial"
        else:
            status = "calculated" if record.payment_status != "pending" else "pending"
        days = [
            _parse_payment_day(item.get("paid_at"))
            for item in active_payments
            if item.get("paid_at")
        ]
        if claimed:
            dates = await self.db.execute(
                select(BankLedgerEntry.entry_date)
                .join(SalaryPaymentClaim, SalaryPaymentClaim.bank_ledger_entry_id == BankLedgerEntry.id)
                .where(
                    SalaryPaymentClaim.salary_record_id == record.id,
                    SalaryPaymentClaim.is_voided.is_(False),
                )
            )
            days.extend(_parse_payment_day(value) for (value,) in dates.all())
        if record.paid_at and legacy_paid:
            days.append(record.paid_at)
        paid_at = max((value for value in days if value), default=None)
        return {
            "status": status,
            "paid_amount": paid,
            "remaining_amount": remaining,
            "paid_at": paid_at.isoformat() if paid_at else None,
            "claimed_amount": claimed,
            "actual_paid_amount": actual_paid,
        }

    async def update_salary_status(self, record: SalaryRecord) -> dict:
        summary = await self.payment_summary(record)
        if summary["status"] in {"calculated", "partial", "paid"}:
            record.payment_status = summary["status"]
        record.paid_at = _parse_payment_day(summary["paid_at"])
        record.snapshot = {**(record.snapshot or {}), "payment_claims_managed": True}
        await self.db.flush()
        return summary

    @staticmethod
    def component_amounts(record: SalaryRecord) -> dict[str, Decimal]:
        amounts = {}
        snapshot_values = (record.snapshot or {}).get("values") or {}
        aliases = {
            "base_salary": "basic",
            "overtime_pay": "overtime_pay",
            "bonus": "bonus",
            "commission": "commission",
            "subsidy": "subsidy",
            "net_salary": "net",
        }
        for key, field in COMPONENT_FIELDS.items():
            amount = money(getattr(record, field, 0))
            if amount == ZERO and aliases[key] in snapshot_values:
                amount = money(snapshot_values[aliases[key]])
            if amount > ZERO:
                amounts[key] = amount
        return amounts

    async def _latest_allocation_batch(self, salary_id: UUID):
        return await self.db.scalar(
            select(SalaryCostAllocationBatch)
            .where(SalaryCostAllocationBatch.salary_record_id == salary_id)
            .order_by(SalaryCostAllocationBatch.version.desc())
            .limit(1)
        )

    async def allocation_preview(self, salary_id: UUID) -> dict:
        record = await self._salary(salary_id)
        if not record:
            raise ValueError("工资记录不存在")
        employee = await self._employee(record.employee_id)
        batch = await self._latest_allocation_batch(salary_id)
        allocation_rows = []
        if batch:
            allocation_rows = list(
                (
                    await self.db.execute(
                        select(SalaryCostAllocation)
                        .where(SalaryCostAllocation.batch_id == batch.id)
                        .order_by(SalaryCostAllocation.position)
                    )
                ).scalars().all()
            )
        used: dict[str, Decimal] = {}
        for row in allocation_rows:
            used[row.component_key] = used.get(row.component_key, ZERO) + money(row.amount)
        components = [
            {
                "key": key,
                "label": COMPONENT_LABELS[key],
                "amount": float(amount),
                "allocated_amount": float(used.get(key, ZERO)),
                "unallocated_amount": float(amount - used.get(key, ZERO)),
            }
            for key, amount in self.component_amounts(record).items()
        ]
        items = [
            {
                "id": str(row.id),
                "component_key": row.component_key,
                "cost_month": row.cost_month,
                "target_type": row.target_type,
                "vehicle_id": str(row.vehicle_id) if row.vehicle_id else None,
                "aerial_vehicle_id": str(row.aerial_vehicle_id) if row.aerial_vehicle_id else None,
                "department": row.department,
                "target_name": row.target_name,
                "allocation_method": row.allocation_method,
                "weight": float(row.weight) if row.weight is not None else None,
                "amount": float(row.amount),
                "reason": row.reason,
            }
            for row in allocation_rows
        ]
        return {
            "salary_record_id": str(record.id),
            "employee_id": str(record.employee_id),
            "employee_name": (record.snapshot or {}).get("employee", {}).get("employee_name")
            or (employee.name if employee else "历史员工"),
            "payroll_month": record.month,
            "payment_status": record.payment_status,
            "locked": bool(record.expense_id or record.payment_status in {"partial", "paid"}),
            "snapshot": record.snapshot or {},
            "components": components,
            "version": batch.version if batch else 0,
            "reason": batch.reason if batch else None,
            "allocations": items,
        }

    async def allocation_vehicle_options(self, keyword: str = "", page: int = 1) -> list[dict]:
        search = (keyword or "").strip()
        queries = []
        states = ("available", "in_use", "maintenance", "assigned", "rented")
        for kind, model in (("vehicle", Vehicle), ("aerial", AerialVehicle)):
            queries.append(
                select(
                    literal(kind).label("kind"),
                    model.id.label("id"),
                    model.plate_number.label("plate"),
                    model.vehicle_name.label("name"),
                    model.status.label("status"),
                ).where(
                    model.deleted_at.is_(None),
                    model.status.in_(states),
                    or_(
                        model.plate_number.ilike(f"%{search}%"),
                        model.vehicle_name.ilike(f"%{search}%"),
                    ),
                )
            )
        options = union_all(*queries).subquery("salary_allocation_vehicles")
        rows = await self.db.execute(
            select(options)
            .order_by(options.c.kind, options.c.plate, options.c.id)
            .offset((page - 1) * 50)
            .limit(50)
        )
        return [dict(row) for row in rows.mappings()]

    async def _resolve_target(self, item: dict):
        target_type = item.get("target_type")
        if target_type == "department":
            department = (item.get("department") or "").strip()
            if not department or len(department) > 128:
                raise ValueError("请选择或填写有效部门")
            return None, None, department, department
        if target_type == "vehicle":
            target_id = item.get("vehicle_id")
            model = Vehicle
            name_column = Vehicle.vehicle_name
            allowed = ("available", "in_use", "maintenance", "assigned", "rented")
            id_key = "vehicle_id"
        elif target_type == "aerial":
            target_id = item.get("aerial_vehicle_id")
            model = AerialVehicle
            name_column = AerialVehicle.vehicle_name
            allowed = ("available", "in_use", "maintenance", "assigned", "rented")
            id_key = "aerial_vehicle_id"
        else:
            raise ValueError("分摊对象类型无效")
        if not target_id:
            raise ValueError("请选择车辆")
        if isinstance(target_id, str):
            target_id = UUID(target_id)
        row = (
            await self.db.execute(
                select(model.id, model.plate_number, name_column)
                .where(model.id == target_id, model.deleted_at.is_(None), model.status.in_(allowed))
                .with_for_update(read=True)
            )
        ).first()
        if not row:
            raise ValueError("分摊车辆不存在或已停用")
        return (target_id if id_key == "vehicle_id" else None,
                target_id if id_key == "aerial_vehicle_id" else None,
                None, f"{row.plate_number} {row[2] or ''}".strip())

    async def save_allocations(self, salary_id: UUID, data: dict, actor_id: UUID) -> dict:
        record = await self._salary(salary_id, lock=True)
        if not record:
            raise ValueError("工资记录不存在")
        reason = (data.get("reason") or "").strip()
        if not reason:
            raise ValueError("请填写本次分摊原因")
        if len(reason) > 500:
            raise ValueError("分摊原因最多500字")
        components = self.component_amounts(record)
        entries = data.get("allocations") or []
        if not components and entries:
            raise ValueError("工资快照没有可分摊的正数工资组件")
        keys = {entry.get("component_key") for entry in entries}
        if "net_salary" in keys and len(keys) > 1:
            raise ValueError("实发合计分摊不能与明细组件分摊混用")
        groups: dict[str, list[dict]] = {}
        for entry in entries:
            key = entry.get("component_key")
            if key not in components:
                raise ValueError(f"工资组件不存在或金额为0：{key}")
            groups.setdefault(key, []).append(entry)
        resolved: list[dict] = []
        seen_targets = set()
        for component_key, group in groups.items():
            methods = {entry.get("allocation_method") for entry in group}
            if len(methods) != 1:
                raise ValueError("同一工资组件须使用同一种分摊方法")
            method = next(iter(methods))
            if method not in {"percentage", "hours", "fixed", "manual"}:
                raise ValueError("分摊方法无效")
            if method in {"percentage", "hours"}:
                if any(entry.get("amount") is not None for entry in group):
                    raise ValueError("比例或工时分摊请填写权重，不要同时填写金额")
                weights = [Decimal(str(entry.get("weight") or 0)) for entry in group]
                amounts = (
                    apportion_by_percentage(components[component_key], weights)
                    if method == "percentage"
                    else apportion_by_hours(components[component_key], weights)
                )
            else:
                if any(entry.get("amount") is None for entry in group):
                    raise ValueError("手工或固定分摊请填写金额")
                weights = [Decimal(str(entry["weight"])) if entry.get("weight") is not None else None for entry in group]
                amounts = validate_manual_allocations(
                    components[component_key], [entry.get("amount") for entry in group]
                )
            for position, (entry, amount, weight) in enumerate(zip(group, amounts, weights)):
                if amount <= ZERO:
                    raise ValueError("分摊金额不足1分，请调整比例或工时")
                vehicle_id, aerial_id, department, target_name = await self._resolve_target(entry)
                target_key = (component_key, entry["target_type"], str(vehicle_id or aerial_id or department).casefold())
                if target_key in seen_targets:
                    raise ValueError("同一工资组件的分摊对象重复")
                seen_targets.add(target_key)
                cost_month = (entry.get("cost_month") or record.month).strip()
                self._check_month(cost_month)
                resolved.append({
                    "component_key": component_key,
                    "cost_month": cost_month,
                    "target_type": entry["target_type"],
                    "vehicle_id": vehicle_id,
                    "aerial_vehicle_id": aerial_id,
                    "department": department,
                    "target_name": target_name,
                    "allocation_method": method,
                    "weight": weight,
                    "amount": amount,
                    "position": len(resolved),
                })
        if resolved and len({item["cost_month"] for item in resolved}) > 1:
            raise ValueError("一个工资分摊版本只能归属一个成本月")
        batch = await self._latest_allocation_batch(salary_id)
        version = (batch.version if batch else 0) + 1
        component_snapshot = {
            key: str(value) for key, value in components.items()
        }
        batch = SalaryCostAllocationBatch(
            salary_record_id=salary_id,
            version=version,
            reason=reason,
            component_snapshot=component_snapshot,
            created_by=actor_id,
        )
        self.db.add(batch)
        await self.db.flush()
        for item in resolved:
            self.db.add(SalaryCostAllocation(
                batch_id=batch.id,
                salary_record_id=salary_id,
                **item,
                reason=reason,
            ))
        await self.db.flush()
        return await self.allocation_preview(salary_id)

    @staticmethod
    def _check_month(month: str):
        if not isinstance(month, str) or len(month) != 7 or month[4] != "-":
            raise ValueError("成本月格式应为 YYYY-MM")
        try:
            year, month_number = map(int, month.split("-"))
            if year < 1900 or not 1 <= month_number <= 12:
                raise ValueError
        except (ValueError, TypeError):
            raise ValueError("成本月格式应为 YYYY-MM") from None

    async def claim_candidates_for_salary(self, salary_id: UUID) -> list[dict]:
        record = await self._salary(salary_id)
        if not record:
            raise ValueError("工资记录不存在")
        employee = await self._employee(record.employee_id)
        if not employee:
            return []
        claimed = (
            select(
                SalaryPaymentClaim.bank_ledger_entry_id.label("entry_id"),
                func.sum(SalaryPaymentClaim.amount).label("claimed"),
            )
            .where(SalaryPaymentClaim.is_voided.is_(False))
            .group_by(SalaryPaymentClaim.bank_ledger_entry_id)
            .subquery()
        )
        rows = await self.db.execute(
            select(
                BankLedgerEntry.id,
                BankLedgerEntry.entry_date,
                BankLedgerEntry.amount,
                BankLedgerEntry.counterparty_name,
                BankLedgerEntry.summary,
                (BankLedgerEntry.amount - func.coalesce(claimed.c.claimed, 0)).label("available_amount"),
            )
            .outerjoin(claimed, claimed.c.entry_id == BankLedgerEntry.id)
            .where(
                BankLedgerEntry.entry_type == "manual",
                BankLedgerEntry.direction == "expense",
                func.lower(func.regexp_replace(func.coalesce(BankLedgerEntry.counterparty_name, ""), r"\s+", "", "g"))
                == _normalized_name(employee.name),
                BankLedgerEntry.amount > func.coalesce(claimed.c.claimed, 0),
            )
            .order_by(BankLedgerEntry.entry_date.desc(), BankLedgerEntry.id)
            .limit(100)
        )
        return [
            {
                "id": str(row.id),
                "entry_date": row.entry_date.isoformat(),
                "amount": float(money(row.amount)),
                "available_amount": float(money(row.available_amount)),
                "counterparty_name": row.counterparty_name,
                "summary": row.summary,
            }
            for row in rows
        ]

    async def claim_candidates_for_entry(self, entry_id: UUID) -> list[dict]:
        entry = await self.db.scalar(select(BankLedgerEntry).where(BankLedgerEntry.id == entry_id))
        if not entry or entry.entry_type != "manual" or entry.direction != "expense":
            raise ValueError("请选择一笔手工支出台账流水")
        employees = list((await self.db.scalars(
            select(Employee).where(
                Employee.deleted_at.is_(None),
                func.lower(func.regexp_replace(func.coalesce(Employee.name, ""), r"\s+", "", "g"))
                == _normalized_name(entry.counterparty_name),
            )
            .limit(2)
        )).all())
        if not employees:
            return []
        if len(employees) > 1:
            raise ValueError("收款方姓名匹配多个员工，请先核实员工身份")
        employee = employees[0]
        if await self.db.scalar(
            select(FinancePersonnelLinks.c.id).where(
                FinancePersonnelLinks.c.entry_id == entry.id,
                FinancePersonnelLinks.c.employee_id.is_not(None),
                FinancePersonnelLinks.c.employee_id != employee.id,
            ).limit(1)
        ):
            return []
        records = (
            await self.db.execute(
                select(SalaryRecord)
                .where(
                    SalaryRecord.employee_id == employee.id,
                    SalaryRecord.payment_status != "pending",
                )
                .order_by(SalaryRecord.month.desc())
                .limit(100)
            )
        ).scalars().all()
        claimed_for_entry = await self.db.scalar(
            select(func.coalesce(func.sum(SalaryPaymentClaim.amount), 0)).where(
                SalaryPaymentClaim.bank_ledger_entry_id == entry.id,
                SalaryPaymentClaim.is_voided.is_(False),
            )
        )
        entry_balance = money(entry.amount) - money(claimed_for_entry)
        result = []
        for record in records:
            summary = await self.payment_summary(record)
            if summary["remaining_amount"] <= ZERO:
                continue
            claimable = min(summary["remaining_amount"], entry_balance)
            if claimable <= ZERO:
                continue
            result.append({
                "salary_id": str(record.id),
                "employee_id": str(employee.id),
                "employee_name": employee.name,
                "month": record.month,
                "net_salary": float(money(record.net_salary)),
                "paid_amount": float(summary["paid_amount"]),
                "remaining_amount": float(claimable),
                "payment_status": summary["status"],
                "entry_date": entry.entry_date.isoformat(),
                "entry_amount": float(money(entry.amount)),
                "entry_available_amount": float(entry_balance),
                "counterparty_name": entry.counterparty_name,
                "entry_summary": entry.summary,
            })
        return result

    async def _claim_context(self, salary_id: UUID, entry_id: UUID, *, lock: bool = False):
        record = await self._salary(salary_id, lock=lock)
        if not record:
            raise ValueError("工资记录不存在")
        employee = await self._employee(record.employee_id)
        if not employee:
            raise ValueError("员工档案不存在，不能认领付款")
        entry_query = select(BankLedgerEntry).where(BankLedgerEntry.id == entry_id)
        if lock:
            entry_query = entry_query.with_for_update()
        entry = await self.db.scalar(entry_query)
        if not entry or entry.entry_type != "manual" or entry.direction != "expense":
            raise ValueError("只能认领已存在的手工支出流水")
        if _normalized_name(entry.counterparty_name) != _normalized_name(employee.name):
            raise ValueError("台账收款方与员工姓名不一致，不能自动认领")
        personnel_link = (
            await self.db.execute(
                select(FinancePersonnelLinks).where(FinancePersonnelLinks.c.entry_id == entry.id)
            )
        ).mappings().first()
        if personnel_link and (
            personnel_link["employee_id"] != employee.id
            or personnel_link["external_id"] is not None
            or personnel_link["driver_id"] is not None
        ):
            raise ValueError("台账人员关联与工资员工不一致，请先复核人员关联")
        if record.payment_status == "pending":
            raise ValueError("请先核算并确认工资")
        managed = (record.snapshot or {}).get("payment_claims_managed")
        if record.payment_status == "paid" and not record.expense_id and not managed:
            raise ValueError("该工资已登记为历史全额发放，请先核对原付款")
        return record, employee, entry, personnel_link

    async def preview_claim(self, salary_id: UUID, entry_id: UUID, amount) -> dict:
        record, employee, entry, _ = await self._claim_context(salary_id, entry_id)
        amount = money(amount)
        if amount <= ZERO:
            raise ValueError("認领金额必须大于0")
        summary = await self.payment_summary(record)
        if amount > summary["remaining_amount"]:
            raise ValueError("认领金额超过工资剩余可付金额")
        claimed_from_entry = await self.db.scalar(
            select(func.coalesce(func.sum(SalaryPaymentClaim.amount), 0)).where(
                SalaryPaymentClaim.bank_ledger_entry_id == entry.id,
                SalaryPaymentClaim.is_voided.is_(False),
            )
        )
        entry_available = money(entry.amount) - money(claimed_from_entry)
        if amount > entry_available:
            raise ValueError("认领金额超过该银行流水剩余可认领金额")
        return {
            "salary_id": str(record.id),
            "employee_id": str(record.employee_id),
            "employee_name": employee.name,
            "salary_month": record.month,
            "salary_total": float(money(record.net_salary)),
            "already_paid": float(summary["paid_amount"]),
            "salary_available_before": float(summary["remaining_amount"]),
            "bank_entry_id": str(entry.id),
            "bank_entry_date": entry.entry_date.isoformat(),
            "bank_entry_amount": float(money(entry.amount)),
            "bank_entry_claimed": float(money(claimed_from_entry)),
            "bank_entry_available_before": float(entry_available),
            "claim_amount": float(amount),
            "salary_available_after": float(summary["remaining_amount"] - amount),
            "bank_entry_available_after": float(entry_available - amount),
            "writes_cash": False,
        }

    async def create_claim(
        self,
        salary_id: UUID,
        entry_id: UUID,
        amount,
        request_id: UUID,
        actor_id: UUID,
    ) -> dict:
        existing_request = await self.db.scalar(
            select(SalaryPaymentClaim).where(SalaryPaymentClaim.request_id == request_id)
        )
        if existing_request:
            if (
                existing_request.salary_record_id != salary_id
                or existing_request.bank_ledger_entry_id != entry_id
                or money(existing_request.amount) != money(amount)
            ):
                raise ValueError("相同请求标识已用于不同的工资认领")
            return self.claim_dict(existing_request)
        record = await self._salary(salary_id)
        if not record:
            raise ValueError("工资记录不存在")
        await self.db.execute(select(Employee.id).where(Employee.id == record.employee_id).with_for_update())
        record, employee, entry, personnel_link = await self._claim_context(salary_id, entry_id, lock=True)
        await self.preview_claim(salary_id, entry_id, amount)
        claim = SalaryPaymentClaim(
            salary_record_id=record.id,
            bank_ledger_entry_id=entry.id,
            amount=money(amount),
            source_snapshot={
                "entry_date": entry.entry_date.isoformat(),
                "amount": str(money(entry.amount)),
                "counterparty_name": entry.counterparty_name,
                "summary": entry.summary,
                "category": entry.category,
                "account_id": str(entry.account_id),
                "employee_id": str(employee.id),
                "employee_name": employee.name,
                "salary_month": record.month,
                "personnel_link_created": not personnel_link,
            },
            request_id=request_id,
            created_by=actor_id,
        )
        self.db.add(claim)
        await self.db.flush()
        if not personnel_link:
            await self.db.execute(FinancePersonnelLinks.insert().values(
                id=uuid4(),
                entry_id=entry.id,
                employee_id=employee.id,
                role="工资认领",
                name=employee.name,
            ))
        await self.update_salary_status(record)
        return self.claim_dict(claim)

    async def void_claim(self, claim_id: UUID, request_id: UUID, reason: str, actor_id: UUID) -> dict:
        reason = (reason or "").strip()
        if not reason:
            raise ValueError("请填写撤销认领原因")
        if len(reason) > 500:
            raise ValueError("撤销原因最多500字")
        previous = await self.db.scalar(
            select(SalaryPaymentClaim).where(SalaryPaymentClaim.void_request_id == request_id)
        )
        if previous:
            if previous.id != claim_id:
                raise ValueError("相同请求标识已用于其他认领")
            return self.claim_dict(previous)
        claim = await self.db.scalar(select(SalaryPaymentClaim).where(SalaryPaymentClaim.id == claim_id))
        if not claim:
            raise ValueError("工资认领记录不存在")
        record = await self._salary(claim.salary_record_id)
        if not record:
            raise ValueError("关联工资记录不存在")
        await self.db.execute(select(Employee.id).where(Employee.id == record.employee_id).with_for_update())
        claim = await self.db.scalar(
            select(SalaryPaymentClaim).where(SalaryPaymentClaim.id == claim_id).with_for_update()
        )
        if claim.is_voided:
            raise ValueError("该工资认领已撤销")
        claim.is_voided = True
        claim.voided_at = datetime.now()
        claim.voided_by = actor_id
        claim.void_reason = reason
        claim.void_request_id = request_id
        if (claim.source_snapshot or {}).get("personnel_link_created"):
            await self.db.execute(
                FinancePersonnelLinks.delete().where(
                    FinancePersonnelLinks.c.entry_id == claim.bank_ledger_entry_id,
                    FinancePersonnelLinks.c.employee_id == record.employee_id,
                    FinancePersonnelLinks.c.role == "工资认领",
                )
            )
        await self.db.flush()
        record = await self._salary(claim.salary_record_id, lock=True)
        await self.update_salary_status(record)
        return self.claim_dict(claim)

    async def payment_history(self, salary_id: UUID) -> dict:
        record = await self._salary(salary_id)
        if not record:
            raise ValueError("工资记录不存在")
        employee = await self._employee(record.employee_id)
        payable_data = await self._payable_data(record)
        actual = [
            {
                "id": payment["id"],
                "kind": "payable_payment",
                "amount": payment["amount"],
                "paid_at": payment.get("paid_at"),
                "status": "voided" if payment.get("is_voided") else "active",
                "payment_method": payment.get("payment_method"),
                "remark": payment.get("remark"),
                "bank_entry_id": None,
            }
            for payment in (payable_data or {}).get("payments", [])
        ]
        claims = (
            await self.db.execute(
                select(SalaryPaymentClaim, BankLedgerEntry)
                .join(BankLedgerEntry, BankLedgerEntry.id == SalaryPaymentClaim.bank_ledger_entry_id)
                .where(SalaryPaymentClaim.salary_record_id == salary_id)
                .order_by(SalaryPaymentClaim.created_at, SalaryPaymentClaim.id)
            )
        ).all()
        history = actual + [
            {
                "id": str(claim.id),
                "kind": "historical_claim",
                "amount": float(money(claim.amount)),
                "paid_at": entry.entry_date.isoformat(),
                "status": "voided" if claim.is_voided else "active",
                "payment_method": None,
                "remark": claim.void_reason if claim.is_voided else entry.summary,
                "bank_entry_id": str(entry.id),
                "counterparty_name": entry.counterparty_name,
            }
            for claim, entry in claims
        ]
        history.sort(key=lambda item: item.get("paid_at") or "", reverse=True)
        summary = await self.payment_summary(record)
        return {
            "salary_id": str(record.id),
            "employee_name": employee.name if employee else "历史员工",
            "month": record.month,
            "net_salary": float(money(record.net_salary)),
            "summary": {
                key: float(value) if isinstance(value, Decimal) else value
                for key, value in summary.items()
            },
            "payments": history,
        }

    async def payment_month_report(self, month: str) -> dict:
        """List payroll cash events by actual payment month, separately from salary cost month."""
        if (
            len(month) != 7
            or month[4] != "-"
            or not month[:4].isdigit()
            or not month[5:].isdigit()
            or not 1 <= int(month[5:]) <= 12
        ):
            raise ValueError("月份格式应为 YYYY-MM")
        year, month_number = int(month[:4]), int(month[5:])
        start_date = date(year, month_number, 1)
        end_date = date(year + 1, 1, 1) if month_number == 12 else date(year, month_number + 1, 1)
        start_at = datetime.combine(start_date, datetime.min.time())
        end_at = datetime.combine(end_date, datetime.min.time())
        rows: list[dict] = []

        actual = await self.db.execute(
            select(PayablePayment, SalaryRecord, Employee)
            .join(
                SalaryRecord,
                and_(
                    PayablePayment.source_type == "expense",
                    PayablePayment.source_id == SalaryRecord.expense_id,
                ),
            )
            .outerjoin(Employee, Employee.id == SalaryRecord.employee_id)
            .where(
                PayablePayment.is_voided.is_(False),
                PayablePayment.paid_at >= start_at,
                PayablePayment.paid_at < end_at,
            )
        )
        for payment, record, employee in actual.all():
            rows.append({
                "id": str(payment.id),
                "employee_id": str(record.employee_id),
                "employee_name": employee.name if employee else (record.snapshot or {}).get("employee", {}).get("employee_name", "历史员工"),
                "cost_month": record.month,
                "payment_date": payment.paid_at.date().isoformat(),
                "payment_month": month,
                "payment_amount": float(money(payment.amount)),
                "payment_kind": "新增工资付款",
                "reference_id": str(record.id),
            })

        claimed = await self.db.execute(
            select(SalaryPaymentClaim, BankLedgerEntry, SalaryRecord, Employee)
            .join(BankLedgerEntry, BankLedgerEntry.id == SalaryPaymentClaim.bank_ledger_entry_id)
            .join(SalaryRecord, SalaryRecord.id == SalaryPaymentClaim.salary_record_id)
            .outerjoin(Employee, Employee.id == SalaryRecord.employee_id)
            .where(
                SalaryPaymentClaim.is_voided.is_(False),
                BankLedgerEntry.entry_date >= start_date,
                BankLedgerEntry.entry_date < end_date,
            )
        )
        for claim, entry, record, employee in claimed.all():
            rows.append({
                "id": str(claim.id),
                "employee_id": str(record.employee_id),
                "employee_name": employee.name if employee else (record.snapshot or {}).get("employee", {}).get("employee_name", "历史员工"),
                "cost_month": record.month,
                "payment_date": entry.entry_date.isoformat(),
                "payment_month": month,
                "payment_amount": float(money(claim.amount)),
                "payment_kind": "认领已有付款",
                "reference_id": str(record.id),
            })

        has_claim = exists(
            select(SalaryPaymentClaim.id).where(
                SalaryPaymentClaim.salary_record_id == SalaryRecord.id
            )
        )
        legacy = await self.db.execute(
            select(SalaryRecord, Employee)
            .outerjoin(Employee, Employee.id == SalaryRecord.employee_id)
            .where(
                SalaryRecord.payment_status == "paid",
                SalaryRecord.expense_id.is_(None),
                SalaryRecord.paid_at >= start_at,
                SalaryRecord.paid_at < end_at,
                ~has_claim,
            )
        )
        for record, employee in legacy.all():
            rows.append({
                "id": str(record.id),
                "employee_id": str(record.employee_id),
                "employee_name": employee.name if employee else (record.snapshot or {}).get("employee", {}).get("employee_name", "历史员工"),
                "cost_month": record.month,
                "payment_date": record.paid_at.date().isoformat(),
                "payment_month": month,
                "payment_amount": float(money(record.net_salary)),
                "payment_kind": "历史工资发放（无应付明细）",
                "reference_id": str(record.id),
            })

        rows.sort(key=lambda item: (item["payment_date"], item["employee_name"], item["id"]))
        return {
            "payment_month": month,
            "total_amount": float(sum((money(row["payment_amount"]) for row in rows), ZERO)),
            "count": len(rows),
            "rows": rows,
        }

    @staticmethod
    def claim_dict(claim: SalaryPaymentClaim) -> dict:
        return {
            "id": str(claim.id),
            "salary_record_id": str(claim.salary_record_id),
            "bank_ledger_entry_id": str(claim.bank_ledger_entry_id),
            "amount": float(money(claim.amount)),
            "request_id": str(claim.request_id),
            "is_voided": bool(claim.is_voided),
            "void_reason": claim.void_reason,
        }
