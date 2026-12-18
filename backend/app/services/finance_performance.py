"""Period performance reports built from separately aggregated business facts.

Every source is grouped before it is merged. People, payments and cost records are
never joined into one raw row set, which would multiply amounts across relations.
"""

from __future__ import annotations

import csv
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from io import StringIO
from uuid import UUID

from sqlalchemy import and_, case, exists, func, or_, select

from app.models.aerial import (
    AerialDailyLedger,
    AerialLedgerParticipant,
    AerialPersonnelExpense,
    AerialPersonnel,
    AerialReceiptMatch,
    AerialReceiptRefund,
    AerialVehicle,
    AerialVehicleCost,
)
from app.models.bank_ledger import BankLedgerEntry
from app.services.vehicle_finance import C as Category, entry_category_match
from app.models.employee import Employee
from app.models.payment import Expense, Payment
from app.models.payable import PayablePayment
from app.models.salary import SalaryRecord
from app.models.salary_accounting import SalaryCostAllocation, SalaryCostAllocationBatch
from app.models.vehicle import (
    Vehicle,
    VehicleCertificate,
    VehicleCostAllocation,
    VehicleDispatch,
    VehicleDriver,
    VehicleFuelRecord,
    VehicleIncident,
    VehicleMaintenanceRecord,
    VehicleTripRecord,
)
from app.models.vehicle_finance import allocations as FinanceAllocations
from app.models.vehicle_links import links as VehicleLinks
from app.models.vehicle_links import periods as VehiclePeriods

CENT = Decimal("0.01")
ZERO = Decimal("0.00")
EXCLUDED_NATURES = ("工资", "提成", "报销", "外聘劳务", "服务收入")
CERTIFICATE_TYPES = ("compulsory_insurance", "commercial_insurance", "annual_inspection")


def _money(value) -> Decimal:
    return Decimal(str(value or 0)).quantize(CENT)


def _month_start(value: date) -> date:
    return value.replace(day=1)


def _month_after(value: date) -> date:
    if value.month == 12:
        return date(value.year + 1, 1, 1)
    return date(value.year, value.month + 1, 1)


class FinancePerformanceService:
    def __init__(self, db):
        self.db = db

    @staticmethod
    def _period(start_date: date | None, end_date: date | None):
        today = date.today()
        start = start_date or _month_start(today)
        end = end_date or today
        if start > end:
            raise ValueError("开始日期不能晚于结束日期")
        if (end - start).days > 731:
            raise ValueError("单次经营分析最多查询两年")
        return datetime.combine(start, time.min), datetime.combine(end + timedelta(days=1), time.min), start, end

    @staticmethod
    def _within(column, start, end):
        return and_(column >= start, column < end)

    async def _sum(self, query) -> dict[str, Decimal]:
        return {
            str(row[0]): _money(row[1])
            for row in (await self.db.execute(query)).all()
        }

    async def _count(self, query) -> dict[str, int]:
        return {str(row[0]): int(row[1] or 0) for row in (await self.db.execute(query)).all()}

    async def _salary_allocations(self, target_type: str, start_month: str, end_month: str):
        latest = (
            select(
                SalaryCostAllocationBatch.salary_record_id.label("salary_id"),
                func.max(SalaryCostAllocationBatch.version).label("version"),
            )
            .group_by(SalaryCostAllocationBatch.salary_record_id)
            .subquery()
        )
        rows = (
            await self.db.execute(
                select(
                    SalaryCostAllocation.salary_record_id,
                    SalaryCostAllocation.component_key,
                    SalaryCostAllocation.vehicle_id,
                    SalaryCostAllocation.aerial_vehicle_id,
                    SalaryCostAllocation.amount,
                )
                .join(SalaryCostAllocationBatch, SalaryCostAllocationBatch.id == SalaryCostAllocation.batch_id)
                .join(
                    latest,
                    and_(
                        latest.c.salary_id == SalaryCostAllocationBatch.salary_record_id,
                        latest.c.version == SalaryCostAllocationBatch.version,
                    ),
                )
                .where(
                    SalaryCostAllocation.target_type == target_type,
                    SalaryCostAllocation.cost_month >= start_month,
                    SalaryCostAllocation.cost_month <= end_month,
                )
                .order_by(SalaryCostAllocation.salary_record_id, SalaryCostAllocation.position)
            )
        ).all()
        selected = {}
        for salary_id, component, vehicle_id, aerial_id, amount in rows:
            target_id = vehicle_id if target_type == "vehicle" else aerial_id
            if target_id is None:
                continue
            item = selected.setdefault(str(salary_id), {"has_net": False, "rows": []})
            item["has_net"] = item["has_net"] or component == "net_salary"
            item["rows"].append((str(target_id), component, _money(amount)))
        totals: dict[str, Decimal] = {}
        for item in selected.values():
            for target_id, component, amount in item["rows"]:
                if item["has_net"] and component != "net_salary":
                    continue
                totals[target_id] = totals.get(target_id, ZERO) + amount
        return totals

    async def _ordinary_metrics(self, start, end, start_day, end_day, start_month, end_month):
        fuel = await self._sum(
            select(VehicleFuelRecord.vehicle_id, func.sum(VehicleFuelRecord.amount))
            .where(VehicleFuelRecord.status.in_(("approved", "reimbursed", "paid")), self._within(VehicleFuelRecord.fuel_time, start, end))
            .group_by(VehicleFuelRecord.vehicle_id)
        )
        maintenance = await self._sum(
            select(VehicleMaintenanceRecord.vehicle_id, func.sum(VehicleMaintenanceRecord.amount))
            .where(VehicleMaintenanceRecord.status.in_(("approved", "paid")), self._within(VehicleMaintenanceRecord.maintenance_date, start, end))
            .group_by(VehicleMaintenanceRecord.vehicle_id)
        )
        scheduled_cert = (
            select(VehicleLinks.c.certificate_id)
            .select_from(VehicleLinks.join(VehiclePeriods, VehicleLinks.c.id == VehiclePeriods.c.link_id))
            .where(VehicleLinks.c.status == "active", VehicleLinks.c.certificate_id.is_not(None))
        )
        cert_ordinary = await self._sum(
            select(VehicleCertificate.vehicle_id, func.sum(VehicleCertificate.amount))
            .where(
                VehicleCertificate.status != "cancelled",
                VehicleCertificate.certificate_type.in_(CERTIFICATE_TYPES),
                VehicleCertificate.id.not_in(scheduled_cert),
                self._within(VehicleCertificate.created_at, start, end),
            )
            .group_by(VehicleCertificate.vehicle_id)
        )
        cert_period = await self._sum(
            select(VehicleCertificate.vehicle_id, func.sum(VehiclePeriods.c.amount))
            .select_from(
                VehicleLinks.join(VehiclePeriods, VehicleLinks.c.id == VehiclePeriods.c.link_id)
                .join(VehicleCertificate, VehicleLinks.c.certificate_id == VehicleCertificate.id)
            )
            .where(
                VehicleLinks.c.status == "active",
                VehicleCertificate.certificate_type.in_(CERTIFICATE_TYPES),
                VehiclePeriods.c.month >= _month_start(start_day),
                VehiclePeriods.c.month < _month_after(end_day),
            )
            .group_by(VehicleCertificate.vehicle_id)
        )
        incident = await self._sum(
            select(
                VehicleIncident.vehicle_id,
                func.sum(VehicleIncident.fine_amount + VehicleIncident.repair_amount),
            )
            .where(VehicleIncident.status.in_(("resolved", "closed")), self._within(VehicleIncident.incident_time, start, end))
            .group_by(VehicleIncident.vehicle_id)
        )
        legacy_manual = await self._sum(
            select(VehicleCostAllocation.vehicle_id, func.sum(VehicleCostAllocation.amount))
            .where(
                VehicleCostAllocation.source_type == "manual",
                self._within(VehicleCostAllocation.allocation_date, start, end),
            )
            .group_by(VehicleCostAllocation.vehicle_id)
        )
        independent, _ = await self._independent_finance_allocations(start, end)
        salary = await self._salary_allocations("vehicle", start_month, end_month)
        dispatches = await self._count(
            select(VehicleDispatch.vehicle_id, func.count())
            .where(
                VehicleDispatch.status.in_(("returned", "completed")),
                self._within(VehicleDispatch.actual_return_time, start, end),
            )
            .group_by(VehicleDispatch.vehicle_id)
        )
        mileage = await self._sum(
            select(VehicleDispatch.vehicle_id, func.sum(VehicleDispatch.actual_distance_km))
            .where(
                VehicleDispatch.status.in_(("returned", "completed")),
                self._within(VehicleDispatch.actual_return_time, start, end),
            )
            .group_by(VehicleDispatch.vehicle_id)
        )
        pending_fuel = await self._sum(
            select(VehicleFuelRecord.vehicle_id, func.sum(VehicleFuelRecord.amount))
            .where(VehicleFuelRecord.status == "pending_review", self._within(VehicleFuelRecord.fuel_time, start, end))
            .group_by(VehicleFuelRecord.vehicle_id)
        )
        pending_maintenance = await self._sum(
            select(VehicleMaintenanceRecord.vehicle_id, func.sum(VehicleMaintenanceRecord.amount))
            .where(VehicleMaintenanceRecord.status == "pending_review", self._within(VehicleMaintenanceRecord.maintenance_date, start, end))
            .group_by(VehicleMaintenanceRecord.vehicle_id)
        )
        return {
            "fuel": fuel,
            "maintenance": maintenance,
            "certificate": self._add(cert_ordinary, cert_period),
            "incident": incident,
            "manual": legacy_manual,
            "independent": independent,
            "salary": salary,
            "dispatches": dispatches,
            "mileage": mileage,
            "pending": self._add(pending_fuel, pending_maintenance),
        }

    async def _aerial_metrics(self, start, end, start_day, end_day, start_month, end_month):
        jobs = await self._count(
            select(AerialDailyLedger.aerial_vehicle_id, func.count(AerialDailyLedger.id))
            .where(self._within(AerialDailyLedger.work_date, start, end))
            .group_by(AerialDailyLedger.aerial_vehicle_id)
        )
        revenue = await self._sum(
            select(AerialDailyLedger.aerial_vehicle_id, func.sum(AerialDailyLedger.final_amount))
            .where(
                AerialDailyLedger.settlement_type.notin_(("free", "included_in_order")),
                self._within(AerialDailyLedger.work_date, start, end),
            )
            .group_by(AerialDailyLedger.aerial_vehicle_id)
        )
        included = await self._sum(
            select(AerialDailyLedger.aerial_vehicle_id, func.sum(AerialDailyLedger.final_amount))
            .where(
                AerialDailyLedger.settlement_type.in_(("free", "included_in_order")),
                self._within(AerialDailyLedger.work_date, start, end),
            )
            .group_by(AerialDailyLedger.aerial_vehicle_id)
        )
        received = await self._sum(
            select(AerialDailyLedger.aerial_vehicle_id, func.sum(AerialDailyLedger.received_amount))
            .where(
                AerialDailyLedger.settlement_type.notin_(("free", "included_in_order")),
                self._within(AerialDailyLedger.work_date, start, end),
            )
            .group_by(AerialDailyLedger.aerial_vehicle_id)
        )
        receivable = await self._sum(
            select(AerialDailyLedger.aerial_vehicle_id, func.sum(AerialDailyLedger.unpaid_amount))
            .where(
                AerialDailyLedger.settlement_type.notin_(("free", "included_in_order")),
                self._within(AerialDailyLedger.work_date, start, end),
            )
            .group_by(AerialDailyLedger.aerial_vehicle_id)
        )
        scheduled_costs = (
            select(VehicleLinks.c.aerial_id)
            .select_from(VehicleLinks.join(VehiclePeriods, VehicleLinks.c.id == VehiclePeriods.c.link_id))
            .where(VehicleLinks.c.status == "active", VehicleLinks.c.aerial_id.is_not(None))
        )
        direct_record = await self._sum(
            select(AerialVehicleCost.aerial_vehicle_id, func.sum(AerialVehicleCost.amount))
            .where(
                AerialVehicleCost.review_status == "approved",
                AerialVehicleCost.id.not_in(scheduled_costs),
                self._within(AerialVehicleCost.cost_date, start, end),
            )
            .group_by(AerialVehicleCost.aerial_vehicle_id)
        )
        scheduled = await self._sum(
            select(AerialVehicleCost.aerial_vehicle_id, func.sum(VehiclePeriods.c.amount))
            .select_from(
                VehicleLinks.join(VehiclePeriods, VehicleLinks.c.id == VehiclePeriods.c.link_id)
                .join(AerialVehicleCost, VehicleLinks.c.aerial_id == AerialVehicleCost.id)
            )
            .where(
                VehicleLinks.c.status == "active",
                VehiclePeriods.c.month >= _month_start(start_day),
                VehiclePeriods.c.month < _month_after(end_day),
            )
            .group_by(AerialVehicleCost.aerial_vehicle_id)
        )
        # Personnel advances are attributed through their work ledger. Aggregate
        # ledger totals separately, then join the one-row-per-ledger result.
        aerial_expense = await self._sum(
            select(AerialDailyLedger.aerial_vehicle_id, func.sum(AerialPersonnelExpense.amount))
            .join(AerialPersonnelExpense, AerialPersonnelExpense.ledger_id == AerialDailyLedger.id)
            .where(
                AerialPersonnelExpense.review_status == "approved",
                self._within(AerialPersonnelExpense.expense_date, start, end),
            )
            .group_by(AerialDailyLedger.aerial_vehicle_id)
        )
        pending = await self._sum(
            select(AerialVehicleCost.aerial_vehicle_id, func.sum(AerialVehicleCost.amount))
            .where(
                AerialVehicleCost.review_status == "pending",
                self._within(AerialVehicleCost.cost_date, start, end),
            )
            .group_by(AerialVehicleCost.aerial_vehicle_id)
        )
        pending_advances = await self._sum(
            select(AerialDailyLedger.aerial_vehicle_id, func.sum(AerialPersonnelExpense.amount))
            .join(AerialPersonnelExpense, AerialPersonnelExpense.ledger_id == AerialDailyLedger.id)
            .where(
                AerialPersonnelExpense.review_status == "pending",
                self._within(AerialPersonnelExpense.expense_date, start, end),
            )
            .group_by(AerialDailyLedger.aerial_vehicle_id)
        )
        independent, _ = await self._independent_finance_allocations(start, end)
        salary = await self._salary_allocations("aerial", start_month, end_month)
        return {
            "jobs": jobs,
            "revenue": revenue,
            "included": included,
            "received": received,
            "receivable": receivable,
            "direct": self._add(direct_record, scheduled, aerial_expense),
            "independent": independent,
            "salary": salary,
            "pending": self._add(pending, pending_advances),
        }

    async def _independent_finance_allocations(self, start, end):
        """Return unmatched independently-owned expenses and their cash movements.

        An active P4 link means the operational record is the recognized cost, so
        its P3 source annotation is excluded from cost totals.
        """
        A = FinanceAllocations
        active_link = exists(
            select(VehicleLinks.c.id).where(
                VehicleLinks.c.allocation_id == A.c.id,
                VehicleLinks.c.status == "active",
            )
        )
        cost_parts = []
        cash_parts = []
        entry_sign = case((BankLedgerEntry.direction == "income", -1), else_=1)
        income_refund = and_(
            BankLedgerEntry.direction == "income",
            or_(
                A.c.refund_of.is_not(None),
                A.c.nature.in_(("退款", "退费", "赔款")),
            ),
        )
        entry_cost = (
            select(
                A.c.vehicle_id.label("vehicle_id"),
                A.c.aerial_id.label("aerial_id"),
                (A.c.amount * entry_sign).label("amount"),
            )
            .select_from(A.join(BankLedgerEntry, A.c.entry_id == BankLedgerEntry.id))
            .where(
                BankLedgerEntry.entry_type == "manual",
                or_(BankLedgerEntry.direction == "expense", income_refund),
                BankLedgerEntry.entry_date >= start.date(),
                BankLedgerEntry.entry_date < end.date(),
                A.c.nature.notin_(EXCLUDED_NATURES),
                ~active_link,
            )
        )
        cost_parts.append(entry_cost)
        cash_parts.append(
            select(
                A.c.vehicle_id.label("vehicle_id"),
                A.c.aerial_id.label("aerial_id"),
                A.c.amount.label("cash_in"),
                func.cast(0, A.c.amount.type).label("cash_out"),
            )
            .select_from(A.join(BankLedgerEntry, A.c.entry_id == BankLedgerEntry.id))
            .where(
                BankLedgerEntry.entry_type == "manual",
                BankLedgerEntry.direction == "income",
                BankLedgerEntry.entry_date >= start.date(),
                BankLedgerEntry.entry_date < end.date(),
                ~exists().where(AerialReceiptMatch.bank_entry_id == BankLedgerEntry.id),
                ~exists(
                    select(Payment.id).where(
                        Payment.bank_ledger_entry_id == BankLedgerEntry.id,
                        Payment.is_voided.is_(False),
                        Payment.archive_batch_id.is_(None),
                    )
                ),
            )
        )
        cash_parts.append(
            select(
                A.c.vehicle_id.label("vehicle_id"),
                A.c.aerial_id.label("aerial_id"),
                func.cast(0, A.c.amount.type).label("cash_in"),
                A.c.amount.label("cash_out"),
            )
            .select_from(A.join(BankLedgerEntry, A.c.entry_id == BankLedgerEntry.id))
            .where(
                BankLedgerEntry.entry_type == "manual",
                BankLedgerEntry.direction == "expense",
                BankLedgerEntry.entry_date >= start.date(),
                BankLedgerEntry.entry_date < end.date(),
                ~exists().where(AerialReceiptRefund.refund_entry_id == BankLedgerEntry.id),
                ~exists(
                    select(Payment.id).where(
                        Payment.bank_ledger_entry_id == BankLedgerEntry.id,
                        Payment.is_voided.is_(False),
                        Payment.archive_batch_id.is_(None),
                    )
                ),
            )
        )
        cash_parts.append(
            select(
                A.c.vehicle_id.label("vehicle_id"),
                A.c.aerial_id.label("aerial_id"),
                case((Payment.record_type == "refund", 0), else_=A.c.amount).label("cash_in"),
                case((Payment.record_type == "refund", A.c.amount), else_=0).label("cash_out"),
            )
            .select_from(A.join(Payment, A.c.payment_id == Payment.id))
            .where(
                Payment.is_voided.is_(False),
                Payment.archive_batch_id.is_(None),
                self._within(func.coalesce(Payment.paid_at, Payment.created_at), start, end),
            )
        )
        cash_parts.append(
            select(
                A.c.vehicle_id.label("vehicle_id"),
                A.c.aerial_id.label("aerial_id"),
                func.cast(0, A.c.amount.type).label("cash_in"),
                A.c.amount.label("cash_out"),
            )
            .select_from(A.join(PayablePayment, A.c.payable_id == PayablePayment.id))
            .where(
                PayablePayment.is_voided.is_(False),
                self._within(PayablePayment.paid_at, start, end),
            )
        )
        cash_parts.append(
            select(
                func.cast(None, A.c.vehicle_id.type).label("vehicle_id"),
                AerialDailyLedger.aerial_vehicle_id.label("aerial_id"),
                AerialReceiptMatch.amount.label("cash_in"),
                func.cast(0, AerialReceiptMatch.__table__.c.amount.type).label("cash_out"),
            )
            .select_from(
                AerialReceiptMatch.__table__.join(BankLedgerEntry, AerialReceiptMatch.bank_entry_id == BankLedgerEntry.id)
                .join(AerialDailyLedger, AerialReceiptMatch.ledger_id == AerialDailyLedger.id)
            )
            .where(
                AerialReceiptMatch.status == "active",
                BankLedgerEntry.entry_date >= start.date(),
                BankLedgerEntry.entry_date < end.date(),
            )
        )
        cash_parts.append(
            select(
                func.cast(None, A.c.vehicle_id.type).label("vehicle_id"),
                AerialDailyLedger.aerial_vehicle_id.label("aerial_id"),
                func.cast(0, AerialReceiptRefund.__table__.c.amount.type).label("cash_in"),
                AerialReceiptRefund.amount.label("cash_out"),
            )
            .select_from(
                AerialReceiptRefund.__table__.join(BankLedgerEntry, AerialReceiptRefund.refund_entry_id == BankLedgerEntry.id)
                .join(AerialDailyLedger, AerialReceiptRefund.ledger_id == AerialDailyLedger.id)
            )
            .where(
                AerialReceiptRefund.status == "active",
                BankLedgerEntry.entry_date >= start.date(),
                BankLedgerEntry.entry_date < end.date(),
            )
        )
        expense_cost = (
            select(
                A.c.vehicle_id.label("vehicle_id"),
                A.c.aerial_id.label("aerial_id"),
                A.c.amount.label("amount"),
            )
            .select_from(A.join(Expense, A.c.expense_id == Expense.id))
            .where(
                Expense.deleted_at.is_(None),
                Expense.expense_date >= start,
                Expense.expense_date < end,
                A.c.nature.notin_(EXCLUDED_NATURES),
                ~active_link,
            )
        )
        cost_parts.append(expense_cost)
        union_costs = cost_parts[0].union_all(*cost_parts[1:]).subquery()
        ordinary = await self._sum(
            select(union_costs.c.vehicle_id, func.sum(union_costs.c.amount))
            .where(union_costs.c.vehicle_id.is_not(None))
            .group_by(union_costs.c.vehicle_id)
        )
        aerial = await self._sum(
            select(union_costs.c.aerial_id, func.sum(union_costs.c.amount))
            .where(union_costs.c.aerial_id.is_not(None))
            .group_by(union_costs.c.aerial_id)
        )
        cash_union = cash_parts[0].union_all(*cash_parts[1:]).subquery()
        cash_in = await self._sum(
            select(cash_union.c.vehicle_id, func.sum(cash_union.c.cash_in))
            .where(cash_union.c.vehicle_id.is_not(None))
            .group_by(cash_union.c.vehicle_id)
        )
        cash_out = await self._sum(
            select(cash_union.c.vehicle_id, func.sum(cash_union.c.cash_out))
            .where(cash_union.c.vehicle_id.is_not(None))
            .group_by(cash_union.c.vehicle_id)
        )
        aerial_cash_in = await self._sum(
            select(cash_union.c.aerial_id, func.sum(cash_union.c.cash_in))
            .where(cash_union.c.aerial_id.is_not(None))
            .group_by(cash_union.c.aerial_id)
        )
        aerial_cash_out = await self._sum(
            select(cash_union.c.aerial_id, func.sum(cash_union.c.cash_out))
            .where(cash_union.c.aerial_id.is_not(None))
            .group_by(cash_union.c.aerial_id)
        )
        return ({**ordinary, **aerial}, {
            "vehicle_in": cash_in,
            "vehicle_out": cash_out,
            "aerial_in": aerial_cash_in,
            "aerial_out": aerial_cash_out,
        })

    @staticmethod
    def _add(*maps):
        result: dict[str, Decimal] = {}
        for values in maps:
            for key, value in values.items():
                result[key] = result.get(key, ZERO) + value
        return result

    async def list_performance(
        self,
        *,
        start_date: date | None = None,
        end_date: date | None = None,
        object_type: str = "all",
        object_id: UUID | None = None,
    ) -> dict:
        if object_type not in {"all", "vehicle", "aerial"}:
            raise ValueError("车辆类型筛选无效")
        start, end, start_day, end_day = self._period(start_date, end_date)
        start_month, end_month = start_day.strftime("%Y-%m"), end_day.strftime("%Y-%m")
        ordinary = await self._ordinary_metrics(start, end, start_day, end_day, start_month, end_month) if object_type in ("all", "vehicle") else {}
        aerial = await self._aerial_metrics(start, end, start_day, end_day, start_month, end_month) if object_type in ("all", "aerial") else {}
        _, cash = await self._independent_finance_allocations(start, end)

        results = []
        if ordinary:
            query = select(Vehicle).where(Vehicle.deleted_at.is_(None))
            if object_id:
                query = query.where(Vehicle.id == object_id)
            rows = (await self.db.execute(query.order_by(Vehicle.plate_number))).scalars().all()
            for vehicle in rows:
                key = str(vehicle.id)
                items = {name: data.get(key, ZERO) for name, data in ordinary.items() if name not in ("dispatches", "mileage")}
                costs = sum((value for name, value in items.items() if name != "pending"), ZERO)
                revenue = ZERO
                results.append(self._serialize(
                    vehicle_type="vehicle", object_id=key, plate=vehicle.plate_number,
                    name=vehicle.vehicle_name, revenue=revenue, included=ZERO,
                    received=ZERO, receivable=ZERO, items=items, costs=costs,
                    pending=items.get("pending", ZERO), dispatches=ordinary["dispatches"].get(key, 0),
                    mileage=ordinary["mileage"].get(key, ZERO), cash_in=cash["vehicle_in"].get(key, ZERO),
                    cash_out=cash["vehicle_out"].get(key, ZERO), profit_is_applicable=False,
                ))
        if aerial:
            query = select(AerialVehicle).where(AerialVehicle.deleted_at.is_(None))
            if object_id:
                query = query.where(AerialVehicle.id == object_id)
            rows = (await self.db.execute(query.order_by(AerialVehicle.plate_number))).scalars().all()
            for vehicle in rows:
                key = str(vehicle.id)
                items = {
                    "direct": aerial["direct"].get(key, ZERO),
                    "independent": aerial["independent"].get(key, ZERO),
                    "salary": aerial["salary"].get(key, ZERO),
                }
                costs = sum(items.values(), ZERO)
                results.append(self._serialize(
                    vehicle_type="aerial", object_id=key, plate=vehicle.plate_number,
                    name=vehicle.vehicle_name, revenue=aerial["revenue"].get(key, ZERO),
                    included=aerial["included"].get(key, ZERO), received=aerial["received"].get(key, ZERO),
                    receivable=aerial["receivable"].get(key, ZERO), items=items, costs=costs,
                    pending=aerial["pending"].get(key, ZERO), dispatches=0, jobs=aerial["jobs"].get(key, 0), mileage=ZERO,
                    cash_in=cash["aerial_in"].get(key, ZERO), cash_out=cash["aerial_out"].get(key, ZERO),
                ))
        results.sort(key=lambda row: (row["vehicle_type"], row["plate_number"]))
        unallocated = {"bank_entries": {"count": 0, "amount": "0.00"}, "expenses": {"count": 0, "amount": "0.00"}}
        if not object_id:
            bank_unallocated = (
                await self.db.execute(
                    select(func.count(BankLedgerEntry.id), func.coalesce(func.sum(BankLedgerEntry.amount), 0))
                    .where(
                        BankLedgerEntry.entry_type == "manual",
                        ~exists().where(FinanceAllocations.c.entry_id == BankLedgerEntry.id),
                        or_(
                            BankLedgerEntry.pending_reason.is_not(None),
                            exists().where(Category.vehicle_required.is_(True), entry_category_match()),
                        ),
                        BankLedgerEntry.entry_date >= start_day,
                        BankLedgerEntry.entry_date <= end_day,
                    )
                )
            ).one()
            expense_unallocated = (
                await self.db.execute(
                    select(func.count(Expense.id), func.coalesce(func.sum(Expense.amount), 0))
                    .where(
                        Expense.deleted_at.is_(None),
                        Expense.pending_reason.is_not(None),
                        Expense.expense_date >= start,
                        Expense.expense_date < end,
                    )
                )
            ).one()
            unallocated = {
                "bank_entries": {"count": int(bank_unallocated[0] or 0), "amount": str(_money(bank_unallocated[1]))},
                "expenses": {"count": int(expense_unallocated[0] or 0), "amount": str(_money(expense_unallocated[1]))},
                "amounts_are_separate_by_source": True,
            }
        return {
            "period": {"start_date": start_day.isoformat(), "end_date": end_day.isoformat()},
            "items": results,
            "unallocated": unallocated,
            "coverage": {
                "ordinary_revenue": "ordinary vehicles have no attributed operating revenue metric",
                "cost_basis": "approved business facts, active benefit schedules, latest salary allocation batch, and unmatched vehicle ownership annotations",
                "pending_amounts_excluded_from_profit": True,
            },
        }

    async def details(
        self,
        *,
        object_type: str,
        object_id: UUID,
        start_date: date | None = None,
        end_date: date | None = None,
    ) -> dict:
        if object_type not in {"vehicle", "aerial"}:
            raise ValueError("车辆类型筛选无效")
        summary = await self.list_performance(
            start_date=start_date,
            end_date=end_date,
            object_type=object_type,
            object_id=object_id,
        )
        if not summary["items"]:
            raise ValueError("车辆不存在或当前用户无权查看")
        start, end, start_day, end_day = self._period(start_date, end_date)
        start_month, end_month = start_day.strftime("%Y-%m"), end_day.strftime("%Y-%m")
        rows: list[dict] = []
        if object_type == "vehicle":
            sources = [
                ("加油", select(VehicleFuelRecord.id, VehicleFuelRecord.fuel_time.label("business_date"), VehicleFuelRecord.amount, VehicleFuelRecord.status, VehicleFuelRecord.gas_station.label("description")).where(VehicleFuelRecord.vehicle_id == object_id, self._within(VehicleFuelRecord.fuel_time, start, end))),
                ("维修保养", select(VehicleMaintenanceRecord.id, VehicleMaintenanceRecord.maintenance_date.label("business_date"), VehicleMaintenanceRecord.amount, VehicleMaintenanceRecord.status, VehicleMaintenanceRecord.maintenance_item.label("description")).where(VehicleMaintenanceRecord.vehicle_id == object_id, self._within(VehicleMaintenanceRecord.maintenance_date, start, end))),
                ("证照周期", select(VehicleCertificate.id, VehicleCertificate.created_at.label("business_date"), VehicleCertificate.amount, VehicleCertificate.status, VehicleCertificate.certificate_type.label("description")).where(VehicleCertificate.vehicle_id == object_id, VehicleCertificate.id.not_in(select(VehicleLinks.c.certificate_id).where(VehicleLinks.c.status == "active", VehicleLinks.c.certificate_id.is_not(None))), self._within(VehicleCertificate.created_at, start, end))),
                ("事故违章", select(VehicleIncident.id, VehicleIncident.incident_time.label("business_date"), (VehicleIncident.fine_amount + VehicleIncident.repair_amount).label("amount"), VehicleIncident.status, VehicleIncident.description).where(VehicleIncident.vehicle_id == object_id, self._within(VehicleIncident.incident_time, start, end))),
                ("其他已分摊费用", select(VehicleCostAllocation.id, VehicleCostAllocation.allocation_date.label("business_date"), VehicleCostAllocation.amount, VehicleCostAllocation.allocation_method.label("status"), VehicleCostAllocation.cost_type.label("description")).where(VehicleCostAllocation.vehicle_id == object_id, VehicleCostAllocation.source_type == "manual", self._within(VehicleCostAllocation.allocation_date, start, end))),
            ]
            for category, query in sources:
                for item in (await self.db.execute(query)).mappings():
                    rows.append(self._detail_row(category, item))
            cert_periods = (
                await self.db.execute(
                    select(VehicleCertificate.id, VehicleCertificate.certificate_type, VehiclePeriods.c.month, VehiclePeriods.c.amount)
                    .select_from(VehicleLinks.join(VehiclePeriods, VehicleLinks.c.id == VehiclePeriods.c.link_id).join(VehicleCertificate, VehicleLinks.c.certificate_id == VehicleCertificate.id))
                    .where(VehicleLinks.c.status == "active", VehicleCertificate.vehicle_id == object_id, VehiclePeriods.c.month >= _month_start(start_day), VehiclePeriods.c.month < _month_after(end_day))
                )
            ).all()
            rows.extend({"category": "周期费用", "source_id": str(r[0]), "business_date": str(r[2]), "amount": str(_money(r[3])), "status": "confirmed", "description": r[1]} for r in cert_periods)
            labor = await self._salary_detail_rows("vehicle", object_id, start_month, end_month)
            rows.extend(labor)
            rows.extend(await self._independent_detail_rows("vehicle", object_id, start, end))
        else:
            ledgers = (
                await self.db.execute(
                    select(AerialDailyLedger.id, AerialDailyLedger.work_date, AerialDailyLedger.final_amount, AerialDailyLedger.payment_status, AerialDailyLedger.ledger_no, AerialDailyLedger.received_amount, AerialDailyLedger.unpaid_amount, AerialDailyLedger.settlement_type)
                    .where(AerialDailyLedger.aerial_vehicle_id == object_id, self._within(AerialDailyLedger.work_date, start, end))
                    .order_by(AerialDailyLedger.work_date, AerialDailyLedger.ledger_no)
                )
            ).mappings().all()
            for row in ledgers:
                rows.append({
                    "category": "作业收入", "source_id": str(row["id"]),
                    "business_date": row["work_date"].isoformat(), "amount": str(_money(row["final_amount"])),
                    "status": row["payment_status"], "description": row["ledger_no"],
                    "received_amount": str(_money(row["received_amount"])), "receivable_amount": str(_money(row["unpaid_amount"])),
                    "settlement_type": row["settlement_type"],
                })
            receipt_rows = (
                await self.db.execute(
                    select(
                        AerialReceiptMatch.id,
                        BankLedgerEntry.entry_date.label("business_date"),
                        AerialReceiptMatch.amount,
                        AerialReceiptMatch.reason.label("description"),
                        BankLedgerEntry.counterparty_name,
                        BankLedgerEntry.summary,
                    )
                    .join(BankLedgerEntry, BankLedgerEntry.id == AerialReceiptMatch.bank_entry_id)
                    .join(AerialDailyLedger, AerialDailyLedger.id == AerialReceiptMatch.ledger_id)
                    .where(
                        AerialDailyLedger.aerial_vehicle_id == object_id,
                        AerialReceiptMatch.status == "active",
                        BankLedgerEntry.entry_date >= start.date(),
                        BankLedgerEntry.entry_date < end.date(),
                    )
                )
            ).mappings().all()
            rows.extend({
                "category": "实际收款",
                "source_id": str(row["id"]),
                "business_date": row["business_date"].isoformat(),
                "amount": str(_money(row["amount"])),
                "status": "已入账",
                "description": " · ".join(filter(None, (row["counterparty_name"], row["summary"], row["description"]))),
            } for row in receipt_rows)
            refund_rows = (
                await self.db.execute(
                    select(
                        AerialReceiptRefund.id,
                        BankLedgerEntry.entry_date.label("business_date"),
                        AerialReceiptRefund.amount,
                        AerialReceiptRefund.reason.label("description"),
                        BankLedgerEntry.counterparty_name,
                        BankLedgerEntry.summary,
                    )
                    .join(BankLedgerEntry, BankLedgerEntry.id == AerialReceiptRefund.refund_entry_id)
                    .join(AerialDailyLedger, AerialDailyLedger.id == AerialReceiptRefund.ledger_id)
                    .where(
                        AerialDailyLedger.aerial_vehicle_id == object_id,
                        AerialReceiptRefund.status == "active",
                        BankLedgerEntry.entry_date >= start.date(),
                        BankLedgerEntry.entry_date < end.date(),
                    )
                )
            ).mappings().all()
            rows.extend({
                "category": "收款退款",
                "source_id": str(row["id"]),
                "business_date": row["business_date"].isoformat(),
                "amount": str(_money(row["amount"])),
                "status": "已入账",
                "description": " · ".join(filter(None, (row["counterparty_name"], row["summary"], row["description"]))),
            } for row in refund_rows)
            costs = (
                await self.db.execute(
                    select(AerialVehicleCost.id, AerialVehicleCost.cost_date.label("business_date"), AerialVehicleCost.amount, AerialVehicleCost.review_status.label("status"), AerialVehicleCost.cost_type.label("description"))
                    .where(AerialVehicleCost.aerial_vehicle_id == object_id, self._within(AerialVehicleCost.cost_date, start, end))
                )
            ).mappings().all()
            rows.extend(self._detail_row("车辆直接成本", row) for row in costs)
            advances = (
                await self.db.execute(
                    select(AerialPersonnelExpense.id, AerialPersonnelExpense.expense_date.label("business_date"), AerialPersonnelExpense.amount, AerialPersonnelExpense.review_status.label("status"), AerialPersonnelExpense.expense_type.label("description"))
                    .join(AerialDailyLedger, AerialDailyLedger.id == AerialPersonnelExpense.ledger_id)
                    .where(AerialDailyLedger.aerial_vehicle_id == object_id, self._within(AerialPersonnelExpense.expense_date, start, end))
                )
            ).mappings().all()
            rows.extend(self._detail_row("作业人员垫付", row) for row in advances)
            scheduled = (
                await self.db.execute(
                    select(AerialVehicleCost.id, AerialVehicleCost.cost_type, VehiclePeriods.c.month, VehiclePeriods.c.amount)
                    .select_from(VehicleLinks.join(VehiclePeriods, VehicleLinks.c.id == VehiclePeriods.c.link_id).join(AerialVehicleCost, VehicleLinks.c.aerial_id == AerialVehicleCost.id))
                    .where(VehicleLinks.c.status == "active", AerialVehicleCost.aerial_vehicle_id == object_id, VehiclePeriods.c.month >= _month_start(start_day), VehiclePeriods.c.month < _month_after(end_day))
                )
            ).all()
            rows.extend({"category": "周期费用分摊", "source_id": str(r[0]), "business_date": str(r[2]), "amount": str(_money(r[3])), "status": "confirmed", "description": r[1]} for r in scheduled)
            rows.extend(await self._salary_detail_rows("aerial", object_id, start_month, end_month))
            rows.extend(await self._independent_detail_rows("aerial", object_id, start, end))
        rows.sort(key=lambda row: (row.get("business_date") or "", row["category"], row["source_id"]))
        return {"period": summary["period"], "summary": summary["items"][0], "details": rows}

    async def _salary_detail_rows(self, target_type: str, object_id: UUID, start_month: str, end_month: str):
        latest = (
            select(SalaryCostAllocationBatch.salary_record_id.label("salary_id"), func.max(SalaryCostAllocationBatch.version).label("version"))
            .group_by(SalaryCostAllocationBatch.salary_record_id).subquery()
        )
        target_col = SalaryCostAllocation.vehicle_id if target_type == "vehicle" else SalaryCostAllocation.aerial_vehicle_id
        rows = (
            await self.db.execute(
                select(SalaryCostAllocation.id, SalaryCostAllocation.salary_record_id, SalaryRecord.month, SalaryRecord.employee_id, SalaryCostAllocation.component_key, SalaryCostAllocation.amount, SalaryCostAllocation.target_name)
                .join(SalaryRecord, SalaryRecord.id == SalaryCostAllocation.salary_record_id)
                .join(SalaryCostAllocationBatch, SalaryCostAllocationBatch.id == SalaryCostAllocation.batch_id)
                .join(latest, and_(latest.c.salary_id == SalaryRecord.id, latest.c.version == SalaryCostAllocationBatch.version))
                .where(target_col == object_id, SalaryCostAllocation.cost_month >= start_month, SalaryCostAllocation.cost_month <= end_month)
            )
        ).all()
        return [{"category": "人工分摊", "source_id": str(r[0]), "salary_record_id": str(r[1]), "business_date": r[2], "employee_id": str(r[3]), "component": r[4], "amount": str(_money(r[5])), "status": "confirmed", "description": r[6]} for r in rows]

    async def _independent_detail_rows(self, target_type: str, object_id: UUID, start, end):
        A = FinanceAllocations
        target_col = A.c.vehicle_id if target_type == "vehicle" else A.c.aerial_id
        active_link = exists(select(VehicleLinks.c.id).where(VehicleLinks.c.allocation_id == A.c.id, VehicleLinks.c.status == "active"))
        result = []
        entry_rows = (
            await self.db.execute(
                select(A.c.id, BankLedgerEntry.id.label("source_id"), BankLedgerEntry.entry_date.label("business_date"), (A.c.amount * case((BankLedgerEntry.direction == "income", -1), else_=1)).label("amount"), A.c.nature.label("description"))
                .join(BankLedgerEntry, BankLedgerEntry.id == A.c.entry_id)
                .where(target_col == object_id, BankLedgerEntry.entry_type == "manual", BankLedgerEntry.entry_date >= start.date(), BankLedgerEntry.entry_date < end.date(), A.c.nature.notin_(EXCLUDED_NATURES), ~active_link)
            )
        ).mappings().all()
        expense_rows = (
            await self.db.execute(
                select(A.c.id, Expense.id.label("source_id"), Expense.expense_date.label("business_date"), A.c.amount, A.c.nature.label("description"))
                .join(Expense, Expense.id == A.c.expense_id)
                .where(target_col == object_id, Expense.deleted_at.is_(None), Expense.expense_date >= start, Expense.expense_date < end, A.c.nature.notin_(EXCLUDED_NATURES), ~active_link)
            )
        ).mappings().all()
        for row in (*entry_rows, *expense_rows):
            result.append({"category": "独立归属费用", "source_id": str(row["source_id"]), "allocation_id": str(row["id"]), "business_date": row["business_date"].isoformat() if hasattr(row["business_date"], "isoformat") else str(row["business_date"]), "amount": str(_money(row["amount"])), "status": "confirmed", "description": row["description"]})
        return result

    @staticmethod
    def _detail_row(category, row):
        return {
            "category": category,
            "source_id": str(row["id"]),
            "business_date": row["business_date"].isoformat() if row["business_date"] and hasattr(row["business_date"], "isoformat") else str(row["business_date"] or ""),
            "amount": str(_money(row["amount"])),
            "status": row["status"],
            "description": row["description"],
        }

    @staticmethod
    def _serialize(*, vehicle_type, object_id, plate, name, revenue, included, received, receivable, items, costs, pending, dispatches, mileage, cash_in, cash_out, jobs=0, profit_is_applicable=True):
        revenue, costs = _money(revenue), _money(costs)
        cash_in, cash_out = _money(cash_in), _money(cash_out)
        return {
            "vehicle_type": vehicle_type,
            "object_id": object_id,
            "plate_number": plate,
            "vehicle_name": name,
            "business_revenue": str(revenue),
            "included_or_free_amount": str(_money(included)),
            "received_amount": str(_money(received)),
            "receivable_amount": str(_money(receivable)),
            "direct_cost": str(_money(items.get("fuel", ZERO) + items.get("maintenance", ZERO) + items.get("certificate", ZERO) + items.get("incident", ZERO) + items.get("direct", ZERO) + items.get("manual", ZERO))),
            "independent_cost": str(_money(items.get("independent", ZERO))),
            "labor_cost": str(_money(items.get("salary", ZERO))),
            "confirmed_cost": str(costs),
            "operating_profit": str(_money(revenue - costs)) if profit_is_applicable else None,
            "cash_inflow": str(cash_in),
            "cash_outflow": str(cash_out),
            "cash_net": str(_money(cash_in - cash_out)),
            "pending_cost": str(_money(pending)),
            "dispatch_count": dispatches,
            "job_count": jobs,
            "mileage_km": str(_money(mileage)),
            "cost_breakdown": {key: str(_money(value)) for key, value in items.items()},
        }

    async def personnel_activity(self, *, start_date: date | None = None, end_date: date | None = None, employee_id: UUID | None = None):
        start, end, start_day, end_day = self._period(start_date, end_date)
        # One activity fact per employee/source. Employee names and job amounts are
        # reference context only; they are never treated as personal revenue.
        participants = (
            await self.db.execute(
                select(
                    Employee.id, Employee.employee_no, Employee.name,
                    AerialLedgerParticipant.id, AerialLedgerParticipant.ledger_id,
                    AerialLedgerParticipant.work_start_time, AerialLedgerParticipant.work_end_time,
                    AerialDailyLedger.actual_start_time, AerialDailyLedger.actual_end_time,
                    AerialDailyLedger.final_amount, AerialDailyLedger.work_date,
                )
                .join(AerialPersonnel, AerialPersonnel.employee_id == Employee.id)
                .join(AerialLedgerParticipant, AerialLedgerParticipant.personnel_id == AerialPersonnel.id)
                .join(AerialDailyLedger, AerialDailyLedger.id == AerialLedgerParticipant.ledger_id)
                .where(
                    AerialLedgerParticipant.is_active.is_(True),
                    self._within(AerialDailyLedger.work_date, start, end),
                    *([Employee.id == employee_id] if employee_id else []),
                )
            )
        ).all()
        fact_map = {}
        for eid, eno, name, source_id, ledger_id, ws, we, ls, le, amount, work_date in participants:
            fact_map[(str(eid), "aerial", str(ledger_id))] = {
                "employee_id": str(eid), "employee_no": eno, "employee_name": name,
                "source_type": "aerial", "source_id": str(source_id), "fact_id": str(ledger_id),
                "business_date": work_date.date().isoformat() if isinstance(work_date, datetime) else work_date.isoformat(),
                "start": ws or ls, "end": we or le, "amount": _money(amount),
            }
        has_operator = exists(
            select(AerialLedgerParticipant.id).where(
                AerialLedgerParticipant.ledger_id == AerialDailyLedger.id,
                AerialLedgerParticipant.personnel_id == AerialDailyLedger.personnel_id,
                AerialLedgerParticipant.role == "operator",
                AerialLedgerParticipant.is_active.is_(True),
            )
        )
        primary = (
            await self.db.execute(
                select(
                    Employee.id, Employee.employee_no, Employee.name, AerialDailyLedger.id,
                    AerialDailyLedger.actual_start_time, AerialDailyLedger.actual_end_time,
                    AerialDailyLedger.final_amount, AerialDailyLedger.work_date,
                )
                .join(AerialPersonnel, AerialPersonnel.id == AerialDailyLedger.personnel_id)
                .join(Employee, Employee.id == AerialPersonnel.employee_id)
                .where(
                    ~has_operator,
                    self._within(AerialDailyLedger.work_date, start, end),
                    *([Employee.id == employee_id] if employee_id else []),
                )
            )
        ).all()
        for eid, eno, name, ledger_id, begin, finish, amount, work_date in primary:
            fact_map[(str(eid), "aerial", str(ledger_id))] = {
                "employee_id": str(eid), "employee_no": eno, "employee_name": name,
                "source_type": "aerial", "source_id": str(ledger_id), "fact_id": str(ledger_id),
                "business_date": work_date.date().isoformat() if isinstance(work_date, datetime) else work_date.isoformat(),
                "start": begin, "end": finish, "amount": _money(amount),
            }
        trips = (
            await self.db.execute(
                select(
                    Employee.id, Employee.employee_no, Employee.name, VehicleTripRecord.id,
                    VehicleTripRecord.dispatch_id, VehicleTripRecord.trip_date,
                    VehicleTripRecord.start_time, VehicleTripRecord.return_time,
                    VehicleTripRecord.distance_km, VehicleDispatch.actual_start_time,
                    VehicleDispatch.actual_return_time,
                )
                .join(VehicleDriver, VehicleDriver.hr_employee_id == Employee.id)
                .join(VehicleTripRecord, VehicleTripRecord.driver_id == VehicleDriver.id)
                .join(VehicleDispatch, VehicleDispatch.id == VehicleTripRecord.dispatch_id)
                .where(
                    VehicleDispatch.status.in_(("arrived", "completed", "returned")),
                    self._within(func.coalesce(VehicleTripRecord.trip_date, VehicleTripRecord.start_time, VehicleDispatch.actual_start_time), start, end),
                    *([Employee.id == employee_id] if employee_id else []),
                )
            )
        ).all()
        for eid, eno, name, trip_id, dispatch_id, trip_date, trip_start, trip_end, distance, dispatch_start, dispatch_end in trips:
            day_value = trip_date or trip_start or dispatch_start
            key = (str(eid), "vehicle", str(dispatch_id))
            current = fact_map.get(key)
            begin, finish = trip_start or dispatch_start, trip_end or dispatch_end
            fact_map[key] = {
                "employee_id": str(eid), "employee_no": eno, "employee_name": name,
                "source_type": "vehicle", "source_id": str(trip_id), "fact_id": str(dispatch_id),
                "business_date": day_value.date().isoformat() if isinstance(day_value, datetime) else day_value.isoformat(),
                "start": min((v for v in (current.get("start") if current else None, begin) if v), default=None),
                "end": max((v for v in (current.get("end") if current else None, finish) if v), default=None),
                "amount": current.get("amount", ZERO) if current else ZERO,
                "distance": _money((current.get("distance", ZERO) if current else ZERO) + _money(distance)),
            }
        # Completed dispatches without a trip record are included once.
        has_trip = exists(select(VehicleTripRecord.id).where(VehicleTripRecord.dispatch_id == VehicleDispatch.id))
        dispatches = (
            await self.db.execute(
                select(
                    Employee.id, Employee.employee_no, Employee.name, VehicleDispatch.id,
                    VehicleDispatch.actual_start_time, VehicleDispatch.actual_return_time,
                )
                .join(VehicleDriver, VehicleDriver.hr_employee_id == Employee.id)
                .join(VehicleDispatch, VehicleDispatch.driver_id == VehicleDriver.id)
                .where(
                    ~has_trip,
                    VehicleDispatch.status.in_(("arrived", "completed", "returned")),
                    VehicleDispatch.actual_start_time.is_not(None),
                    self._within(VehicleDispatch.actual_start_time, start, end),
                    *([Employee.id == employee_id] if employee_id else []),
                )
            )
        ).all()
        for eid, eno, name, dispatch_id, begin, finish in dispatches:
            fact_map[(str(eid), "vehicle", str(dispatch_id))] = {
                "employee_id": str(eid), "employee_no": eno, "employee_name": name,
                "source_type": "vehicle", "source_id": str(dispatch_id), "fact_id": str(dispatch_id),
                "business_date": begin.date().isoformat(), "start": begin, "end": finish,
                "amount": ZERO, "distance": ZERO,
            }
        salary = await self._employee_salary_costs(start_month=start_day.strftime("%Y-%m"), end_month=end_day.strftime("%Y-%m"), employee_id=employee_id)
        grouped = {}
        for fact in fact_map.values():
            row = grouped.setdefault(fact["employee_id"], {
                "employee_id": fact["employee_id"], "employee_no": fact["employee_no"],
                "employee_name": fact["employee_name"], "activities": [],
            })
            row["activities"].append(fact)
        salary_only_ids = set(salary) - set(grouped)
        if salary_only_ids:
            people = (
                await self.db.execute(
                    select(Employee.id, Employee.employee_no, Employee.name)
                    .where(Employee.id.in_([UUID(value) for value in salary_only_ids]))
                )
            ).all()
            for eid, employee_no, employee_name in people:
                grouped[str(eid)] = {
                    "employee_id": str(eid), "employee_no": employee_no,
                    "employee_name": employee_name, "activities": [],
                }
        result = []
        for eid, row in grouped.items():
            intervals = {}
            days = set()
            aerial_ids = set()
            job_amount = ZERO
            distance = ZERO
            for fact in row["activities"]:
                days.add(fact["business_date"])
                begin, finish = fact.get("start"), fact.get("end")
                if begin and finish and finish >= begin:
                    intervals.setdefault(fact["business_date"], []).append((begin, finish))
                if fact["source_type"] == "aerial" and fact["fact_id"] not in aerial_ids:
                    aerial_ids.add(fact["fact_id"])
                    job_amount += fact["amount"]
                distance += fact.get("distance", ZERO)
            hours = sum((self._merged_hours(items) for items in intervals.values()), Decimal("0.00"))
            row_salary = salary.get(eid, ZERO)
            result.append({
                "employee_id": eid,
                "employee_no": row["employee_no"],
                "employee_name": row["employee_name"],
                "activity_count": len(row["activities"]),
                "business_days": len(days),
                "work_hours": str(hours),
                "aerial_job_amount_reference": str(_money(job_amount)),
                "vehicle_distance_km": str(_money(distance)),
                "allocated_labor_cost": str(_money(row_salary)),
                "activity_details": [self._activity_dict(fact) for fact in row["activities"]],
                "amount_is_not_personal_revenue": True,
            })
        result.sort(key=lambda row: (row["employee_name"], row["employee_id"]))
        return {"period": {"start_date": start_day.isoformat(), "end_date": end_day.isoformat()}, "items": result}

    async def _employee_salary_costs(self, *, start_month: str, end_month: str, employee_id: UUID | None = None):
        latest = (
            select(SalaryCostAllocationBatch.salary_record_id.label("salary_id"), func.max(SalaryCostAllocationBatch.version).label("version"))
            .group_by(SalaryCostAllocationBatch.salary_record_id).subquery()
        )
        rows = (
            await self.db.execute(
                select(
                    SalaryRecord.employee_id, SalaryRecord.id, SalaryCostAllocation.component_key,
                    func.sum(SalaryCostAllocation.amount),
                )
                .join(SalaryCostAllocationBatch, SalaryCostAllocationBatch.salary_record_id == SalaryRecord.id)
                .join(SalaryCostAllocation, SalaryCostAllocation.batch_id == SalaryCostAllocationBatch.id)
                .join(latest, and_(latest.c.salary_id == SalaryRecord.id, latest.c.version == SalaryCostAllocationBatch.version))
                .where(
                    SalaryCostAllocation.cost_month >= start_month,
                    SalaryCostAllocation.cost_month <= end_month,
                    *([SalaryRecord.employee_id == employee_id] if employee_id else []),
                )
                .group_by(SalaryRecord.employee_id, SalaryRecord.id, SalaryCostAllocation.component_key)
            )
        ).all()
        per_salary = {}
        for eid, salary_id, component, amount in rows:
            data = per_salary.setdefault(str(salary_id), {"employee_id": str(eid), "has_net": False, "items": []})
            data["has_net"] = data["has_net"] or component == "net_salary"
            data["items"].append((component, _money(amount)))
        totals = {}
        for data in per_salary.values():
            amount = sum((value for key, value in data["items"] if not data["has_net"] or key == "net_salary"), ZERO)
            totals[data["employee_id"]] = totals.get(data["employee_id"], ZERO) + amount
        return totals

    @staticmethod
    def _merged_hours(intervals):
        if not intervals:
            return Decimal("0.00")
        intervals = sorted(intervals)
        merged = []
        for begin, end in intervals:
            if not merged or begin > merged[-1][1]:
                merged.append([begin, end])
            elif end > merged[-1][1]:
                merged[-1][1] = end
        seconds = sum((end - begin).total_seconds() for begin, end in merged)
        return Decimal(str(seconds / 3600)).quantize(Decimal("0.01"))

    @staticmethod
    def _activity_dict(fact):
        return {
            "source_type": fact["source_type"], "source_id": fact["source_id"],
            "business_date": fact["business_date"], "start_time": fact["start"].isoformat() if fact.get("start") else None,
            "end_time": fact["end"].isoformat() if fact.get("end") else None,
            "job_amount_reference": str(_money(fact["amount"])),
            "distance_km": str(_money(fact.get("distance", ZERO))),
        }

    async def export_csv(self, **params) -> str:
        report = await self.list_performance(**params)
        output = StringIO()
        writer = csv.writer(output)
        writer.writerow(["类型", "车牌", "车辆", "期间", "业务收入", "含费/免费参考额", "实收", "待收", "直接成本", "独立费用", "人工归属", "确认成本", "暂估经营利润（仅扣已确认成本）", "现金流入", "现金流出", "现金净流入", "待审核成本", "普通车出车次数", "高空作业次数", "里程公里"])
        period = f"{report['period']['start_date']} ~ {report['period']['end_date']}"
        for row in report["items"]:
            values = [
                "高空作业车" if row["vehicle_type"] == "aerial" else "普通车辆",
                row["plate_number"], row["vehicle_name"], period,
                row["business_revenue"], row["included_or_free_amount"], row["received_amount"], row["receivable_amount"],
                row["direct_cost"], row["independent_cost"], row["labor_cost"], row["confirmed_cost"], row["operating_profit"],
                row["cash_inflow"], row["cash_outflow"], row["cash_net"], row["pending_cost"], row["dispatch_count"] if row["vehicle_type"] == "vehicle" else "",
                row["job_count"] if row["vehicle_type"] == "aerial" else "", row["mileage_km"],
            ]
            safe = ["'" + value if isinstance(value, str) and value.startswith(("=", "+", "-", "@")) else value for value in values]
            writer.writerow(safe)
        return "\ufeff" + output.getvalue()

    async def export_personnel_csv(self, **params) -> str:
        report = await self.personnel_activity(**params)
        output = StringIO()
        writer = csv.writer(output)
        writer.writerow(["工号", "员工", "业务活动数", "业务日", "核验工时", "参与作业金额（参考）", "车辆里程(km)", "已分摊人工成本", "说明"])
        period = f"{report['period']['start_date']} ~ {report['period']['end_date']}"
        for row in report["items"]:
            values = [
                row["employee_no"], row["employee_name"], row["activity_count"],
                row["business_days"], row["work_hours"], row["aerial_job_amount_reference"],
                row["vehicle_distance_km"], row["allocated_labor_cost"],
                f"{period}；参与作业金额仅作背景，不代表个人业绩",
            ]
            safe = ["'" + value if isinstance(value, str) and value.startswith(("=", "+", "-", "@")) else value for value in values]
            writer.writerow(safe)
        return "\ufeff" + output.getvalue()
