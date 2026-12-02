from datetime import datetime, timedelta, time
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy import and_, func, select, or_
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.permissions import PERM_REPORT_READ, PERM_REPORT_VIEW_FINANCIAL, user_has_permission
from app.models.business_document import BusinessDocument, BusinessDocumentVersion
from app.models.contract import Contract, ContractDocument
from app.models.customer import Customer
from app.models.payment import Payment, PaymentAllocation
from app.repositories.payment_repo import active_unambiguous_contract_links
from app.models.task import DesignTask, InstallationTask, ProductionTask
from app.services.business_document_service import BusinessDocumentService
from app.services.vehicle_dashboard_service import VehicleDashboardService

_BUSINESS_TIMEZONE = ZoneInfo("Asia/Shanghai")


def _business_now_naive() -> datetime:
    """Return Shanghai business time as naive datetime for existing DB columns."""
    return datetime.now(_BUSINESS_TIMEZONE).replace(tzinfo=None)


def _report_order_scope():
    """Include a recycled order only when its latest cancellation recorded a settlement."""
    version = BusinessDocumentVersion
    change_type = version.snapshot["change_type"].astext
    latest_cancellation = (
        select(change_type)
        .where(
            version.document_id == BusinessDocument.id,
            or_(change_type == "order_cancelled", version.snapshot["auto_recycled"].astext == "true"),
        )
        .order_by(version.version_no.desc())
        .limit(1)
        .correlate(BusinessDocument)
        .scalar_subquery()
    )
    return and_(
        BusinessDocument.doc_type == "order",
        BusinessDocument.status != "pending_confirm",
        or_(BusinessDocument.status != "cancelled", latest_cancellation == "order_cancelled"),
        or_(BusinessDocument.deleted_at.is_(None), BusinessDocument.total_amount > 0, BusinessDocument.paid_amount > 0),
    )


class ReportService:
    def __init__(self, db: AsyncSession, viewer=None):
        self.db = db
        self.viewer = viewer

    @property
    def can_view_financial(self) -> bool:
        """Financial reports require an explicit permission, not just login."""
        return self.viewer is not None and user_has_permission(
            self.viewer,
            PERM_REPORT_VIEW_FINANCIAL,
        )

    @property
    def can_view_report(self) -> bool:
        """Operational reports are separate from their financial fields."""
        return self.viewer is not None and (
            user_has_permission(self.viewer, PERM_REPORT_READ)
            or self.can_view_financial
        )

    async def get_dashboard(self) -> dict:
        now = _business_now_naive()
        today = now.date()
        month_start = today.replace(day=1)

        today_start = datetime(today.year, today.month, today.day)
        today_end = today_start + timedelta(days=1)
        month_start_dt = datetime(month_start.year, month_start.month, 1)

        financial_data = {}
        if self.can_view_financial:
            today_orders = await self._sum_orders(today_start, today_end - timedelta(microseconds=1))
            month_orders = await self._sum_orders(month_start_dt, now)

            today_payments = await self._sum_payments(today_start, today_end)
            month_payments = await self._sum_payments(month_start_dt, today_end)

            month_unpaid = await self._calc_month_unpaid(month_start_dt, now)
            financial_data = {
                "today_order_amount": float(today_orders or 0),
                "today_payment_amount": float(today_payments or 0),
                "month_order_amount": float(month_orders or 0),
                "month_payment_amount": float(month_payments or 0),
                "month_unpaid_amount": float(month_unpaid or 0),
            }

        pending_design = await self._count_tasks(DesignTask, ["pending", "designing", "pending_review", "revision"])
        pending_production = await self._count_tasks(ProductionTask, ["pending", "queued", "in_progress", "qc_check", "rework"])
        pending_installation = await self._count_tasks(InstallationTask, ["pending", "assigned", "in_progress", "pending_acceptance"])

        overdue_orders = await self._count_overdue_orders()

        result = {
            "pending_design_count": pending_design,
            "pending_production_count": pending_production,
            "pending_installation_count": pending_installation,
            "overdue_order_count": overdue_orders,
        }
        result.update(financial_data)
        if self.can_view_financial:
            result["customer_debt_ranking"] = await self._customer_debt_ranking()
        return result

    def _ensure_report_access(self) -> None:
        if not self.can_view_report:
            raise PermissionError("没有查看运营报表的权限")

    def _ensure_financial_access(self) -> None:
        if not self.can_view_financial:
            raise PermissionError("没有查看财务报表的权限")

    async def get_daily_report(self, report_date: str | None = None) -> dict:
        self._ensure_report_access()
        if report_date:
            d = datetime.fromisoformat(report_date)
        else:
            d = _business_now_naive()
        day_start = datetime(d.year, d.month, d.day)
        day_end = datetime(d.year, d.month, d.day, 23, 59, 59)

        orders = await self._list_orders_in_range(day_start, day_end)
        payments = await self._list_payments_in_range(day_start, day_end) if self.can_view_financial else []
        new_customers = await self._count_new_customers(day_start, day_end)

        # 车辆日报包含费用字段，未获得财务权限时不返回，避免通过运营报表旁路读取成本。
        vehicle_report = None
        if self.can_view_financial:
            vehicle_svc = VehicleDashboardService(self.db)
            vehicle_report = await vehicle_svc.get_daily_report(report_date)

        return {
            "date": d.strftime("%Y-%m-%d"),
            "order_count": len(orders),
            "order_amount": float(sum(o.total_amount for o in orders)) if self.can_view_financial else None,
            "payment_count": len(payments) if self.can_view_financial else None,
            "payment_amount": float(sum(p.amount for p in payments)) if self.can_view_financial else None,
            "new_customer_count": new_customers,
            "orders": [
                BusinessDocumentService._to_ref(o, viewer=self.viewer)
                for o in orders
            ],
            "payments": [
                {"id": str(p.id), "payment_no": p.payment_no, "amount": float(p.amount),
                 "payment_method": p.payment_method, "is_voided": p.is_voided}
                for p in payments
            ],
            "vehicle": vehicle_report,
        }

    async def get_monthly_report(self, year: int | None = None, month: int | None = None) -> dict:
        self._ensure_report_access()
        now = _business_now_naive()
        y = year or now.year
        m = month or now.month
        month_start = datetime(y, m, 1)
        if m == 12:
            month_end = datetime(y + 1, 1, 1)
        else:
            month_end = datetime(y, m + 1, 1)

        orders = await self._list_orders_in_range(month_start, month_end)
        payments = await self._list_payments_in_range(month_start, month_end) if self.can_view_financial else []

        order_amount = float(sum(o.total_amount for o in orders)) if self.can_view_financial else None
        payment_amount = float(sum(p.amount for p in payments)) if self.can_view_financial else None

        status_breakdown = {}
        for o in orders:
            s = o.status
            status_breakdown[s] = status_breakdown.get(s, 0) + 1

        return {
            "year": y,
            "month": m,
            "order_count": len(orders),
            "order_amount": order_amount,
            "payment_count": len(payments) if self.can_view_financial else None,
            "payment_amount": payment_amount,
            "unpaid_amount": sum(max(0, float(order.unpaid_amount or 0)) for order in orders) if self.can_view_financial else None,
            "status_breakdown": status_breakdown,
            "orders": [
                BusinessDocumentService._to_ref(o, viewer=self.viewer)
                for o in orders
            ],
        }

    async def get_customer_debt(self) -> list:
        """Return receivables from contracts and eligible standalone orders."""
        self._ensure_financial_access()
        # Fetch all active customers
        c_result = await self.db.execute(
            select(Customer).where(Customer.deleted_at.is_(None)).order_by(Customer.name)
        )
        customers = c_result.scalars().all()

        if not customers:
            return []

        customer_ids = [c.id for c in customers]

        # Batch-fetch all contracts grouped by customer
        contracts_result = await self.db.execute(
            select(Contract)
            .where(Contract.deleted_at.is_(None), Contract.customer_id.in_(customer_ids))
            .order_by(Contract.created_at.desc())
        )
        all_contracts = contracts_result.scalars().all()

        # Batch-fetch all orders grouped by customer
        orders_result = await self.db.execute(
            select(BusinessDocument)
            .where(
                _report_order_scope(),
                BusinessDocument.customer_id.in_(customer_ids),
            )
            .order_by(
                BusinessDocument.order_date.desc().nullslast(),
                BusinessDocument.created_at.desc(),
            )
        )
        all_orders = orders_result.scalars().all()

        # Batch-fetch all quotes grouped by customer (exclude converted ones)
        quotes_result = await self.db.execute(
            select(BusinessDocument)
            .where(BusinessDocument.deleted_at.is_(None), BusinessDocument.doc_type == "quote",
                   BusinessDocument.customer_id.in_(customer_ids), BusinessDocument.status != "converted")
            .order_by(BusinessDocument.created_at.desc())
        )
        all_quotes = quotes_result.scalars().all()

        # Batch-fetch last payment date per customer
        lp_result = await self.db.execute(
            select(
                Payment.customer_id,
                func.max(Payment.paid_at).label("last_payment"),
            )
            .where(Payment.customer_id.in_(customer_ids), Payment.active())
            .group_by(Payment.customer_id)
        )
        last_payments = {r.customer_id: r.last_payment for r in lp_result.all()}

        # 框架合同项目关联的单据（contract_id → document_ids 映射，用于填充框架合同下的 orders/quotes）
        from app.models.framework_contract import FrameworkContractProject
        from app.models.framework_contract import (
            FrameworkContractProjectDocument as FCPD,
        )
        all_contract_ids = [ct.id for ct in all_contracts]
        fw_doc_ids_by_contract: dict[UUID, set[UUID]] = {}
        fw_contract_ids = [ct.id for ct in all_contracts if ct.contract_type == "框架合同"]
        if fw_contract_ids:
            fcpd_result = await self.db.execute(
                select(FrameworkContractProject.contract_id, FCPD.document_id)
                .select_from(FCPD)
                .join(FrameworkContractProject, FCPD.project_id == FrameworkContractProject.id)
                .where(FrameworkContractProject.contract_id.in_(fw_contract_ids))
            )
            for contract_id, doc_id in fcpd_result.all():
                fw_doc_ids_by_contract.setdefault(contract_id, set()).add(doc_id)

        # Batch-fetch paid_amount per contract. New receipts use allocations;
        # rows without allocations are historical order-level receipts.
        contract_ids = all_contract_ids
        paid_map: dict[UUID, float] = {}
        if contract_ids:
            from sqlalchemy import exists, union_all

            allocation_exists = ~exists(
                select(PaymentAllocation.id).where(
                    PaymentAllocation.payment_id == Payment.id
                )
            )
            regular_allocation_rows = (
                select(
                    PaymentAllocation.contract_id.label("contract_id"),
                    PaymentAllocation.allocated_amount.label("amount"),
                )
                .select_from(PaymentAllocation)
                .join(Payment, Payment.id == PaymentAllocation.payment_id)
                .join(Contract, Contract.id == PaymentAllocation.contract_id)
                .where(
                    PaymentAllocation.contract_id.in_(contract_ids),
                    Contract.contract_type != "框架合同",
                    Payment.active(),
                )
            )
            unique_links = active_unambiguous_contract_links()
            regular_legacy_rows = (
                select(
                    unique_links.c.contract_id,
                    Payment.amount.label("amount"),
                )
                .select_from(Payment)
                .join(unique_links, unique_links.c.document_id == Payment.document_id)
                .join(Contract, Contract.id == unique_links.c.contract_id)
                .where(
                    unique_links.c.contract_id.in_(contract_ids),
                    Contract.contract_type != "框架合同",
                    Payment.active(),
                    allocation_exists,
                )
            )
            regular_source = union_all(
                regular_allocation_rows,
                regular_legacy_rows,
            ).subquery()
            paid_result = await self.db.execute(
                select(
                    regular_source.c.contract_id,
                    func.coalesce(func.sum(regular_source.c.amount), 0),
                )
                .group_by(regular_source.c.contract_id)
            )
            paid_map = {row[0]: float(row[1]) for row in paid_result.all()}
            # 框架合同：通过合同分配及项目关联订单计算已收金额
            fw_contract_ids_paid = [ct.id for ct in all_contracts if ct.contract_type == "框架合同"]
            if fw_contract_ids_paid:
                fw_allocation_rows = (
                    select(
                        PaymentAllocation.contract_id.label("contract_id"),
                        PaymentAllocation.allocated_amount.label("amount"),
                    )
                    .select_from(PaymentAllocation)
                    .join(Payment, Payment.id == PaymentAllocation.payment_id)
                    .join(Contract, Contract.id == PaymentAllocation.contract_id)
                    .where(
                        PaymentAllocation.contract_id.in_(fw_contract_ids_paid),
                        Contract.contract_type == "框架合同",
                        Payment.active(),
                    )
                )
                fw_legacy_rows = (
                    select(
                        unique_links.c.contract_id,
                        Payment.amount.label("amount"),
                    )
                    .select_from(Payment)
                    .join(unique_links, unique_links.c.document_id == Payment.document_id)
                    .join(Contract, Contract.id == unique_links.c.contract_id)
                    .where(
                        unique_links.c.contract_id.in_(fw_contract_ids_paid),
                        Contract.contract_type == "框架合同",
                        Payment.active(),
                        allocation_exists,
                    )
                )
                fw_source = union_all(fw_allocation_rows, fw_legacy_rows).subquery()
                fw_paid_result = await self.db.execute(
                    select(
                        fw_source.c.contract_id,
                        func.coalesce(func.sum(fw_source.c.amount), 0),
                    )
                    .group_by(fw_source.c.contract_id)
                )
                for row in fw_paid_result.all():
                    paid_map[row[0]] = float(row[1])

        # Batch-fetch framework contract project totals (框架合同金额 = 子项目合计)
        from app.models.framework_contract import FrameworkContractProject
        fw_total_map: dict[UUID, float] = {}
        fw_contract_ids = [ct.id for ct in all_contracts if ct.contract_type == "框架合同"]
        if fw_contract_ids:
            fw_result = await self.db.execute(
                select(
                    FrameworkContractProject.contract_id,
                    func.coalesce(func.sum(FrameworkContractProject.project_amount), 0),
                )
                .where(
                    FrameworkContractProject.contract_id.in_(fw_contract_ids),
                    FrameworkContractProject.deleted_at.is_(None),
                )
                .group_by(FrameworkContractProject.contract_id)
            )
            fw_total_map = {row[0]: float(row[1]) for row in fw_result.all()}

        # Build response
        # 构建 document ID → 对象 映射（用于框架合同项目关联的单据查找）
        all_docs_by_id: dict[UUID, BusinessDocument] = {}
        for doc in all_orders + all_quotes:
            all_docs_by_id[doc.id] = doc

        debts = []
        linked_order_ids = {doc.id for contract in all_contracts for doc in (contract.documents or []) if doc.doc_type == "order"}
        linked_order_ids.update(doc_id for ids in fw_doc_ids_by_contract.values() for doc_id in ids)
        for c in customers:
            standalone = [order for order in all_orders if order.customer_id == c.id and order.id not in linked_order_ids]
            customer_contracts = [ct for ct in all_contracts if ct.customer_id == c.id]

            if not customer_contracts and not standalone:
                continue

            # Stats from contracts (paid_amount from actual payments, not stored value)
            # 框架合同金额 = 子项目合计
            total_contract = 0.0
            for ct in customer_contracts:
                if ct.contract_type == "框架合同":
                    total_contract += fw_total_map.get(ct.id, 0.0)
                else:
                    total_contract += float(ct.total_amount)
            total_paid = sum(paid_map.get(ct.id, 0.0) for ct in customer_contracts)
            contract_debt = max(0.0, total_contract - total_paid)
            total_contract += sum(float(order.total_amount or 0) for order in standalone)
            total_paid += sum(float(order.paid_amount or 0) for order in standalone)
            total_debt = contract_debt + sum(max(0.0, float(order.unpaid_amount or 0)) for order in standalone)
            lp = last_payments.get(c.id)

            def _ct_amount(ct):
                if ct.contract_type == "框架合同":
                    return fw_total_map.get(ct.id, 0.0)
                return float(ct.total_amount)

            # 获取某合同关联的单据（框架合同从项目关联获取，常规合同从 contract_documents 获取）
            def _get_ct_docs(ct, doc_type: str) -> list:
                if ct.contract_type == "框架合同":
                    dids = fw_doc_ids_by_contract.get(ct.id, set())
                    return [all_docs_by_id[did] for did in dids
                            if did in all_docs_by_id and all_docs_by_id[did].doc_type == doc_type]
                return [d for d in (ct.documents or []) if d.doc_type == doc_type]

            # 获取合同科室/部门（取第一个关联单据的部门）
            def _get_ct_dept(ct):
                for d in _get_ct_docs(ct, "order"):
                    if d.department:
                        return d.department
                for d in _get_ct_docs(ct, "quote"):
                    if d.department:
                        return d.department
                return None

            debts.append({
                "customer_id": str(c.id),
                "customer_name": c.name,
                "debt_amount": float(total_debt),
                "total_order_amount": float(total_contract),
                "total_paid": float(total_paid),
                "contract_count": len(customer_contracts),
                "last_payment_date": lp.isoformat() if lp else None,
                "standalone_orders": [{**BusinessDocumentService._to_ref(order, viewer=self.viewer), "order_no": order.doc_no,
                    "paid_amount": float(order.paid_amount or 0), "unpaid_amount": max(0, float(order.unpaid_amount or 0))} for order in standalone],
                "contracts": [
                    {
                        "id": str(ct.id),
                        "contract_no": ct.contract_no,
                        "project_name": ct.project_name,
                        "department": _get_ct_dept(ct),
                        "total_amount": _ct_amount(ct),
                        "paid_amount": paid_map.get(ct.id, 0.0),
                        "unpaid_amount": max(0, _ct_amount(ct) - paid_map.get(ct.id, 0.0)),
                        "status": ct.status,
                        "contract_type": ct.contract_type,
                        "orders": [
                            BusinessDocumentService._to_ref(
                                d,
                                viewer=self.viewer,
                            )
                            for d in _get_ct_docs(ct, "order")
                        ],
                        "quotes": [
                            BusinessDocumentService._to_ref(
                                d,
                                viewer=self.viewer,
                            )
                            for d in _get_ct_docs(ct, "quote")
                        ],
                    }
                    for ct in customer_contracts
                ],
            })
        return debts

    async def _sum_orders(self, start: datetime, end: datetime) -> float:
        result = await self.db.execute(
            select(func.coalesce(func.sum(BusinessDocument.total_amount), 0)).where(
                _report_order_scope(),
                BusinessDocument.order_date >= start.date(),
                BusinessDocument.order_date <= end.date(),
            )
        )
        return result.scalar() or 0

    async def _sum_payments(self, start: datetime, end: datetime) -> float:
        result = await self.db.execute(
            select(func.coalesce(func.sum(Payment.amount), 0))
            .where(and_(Payment.active(), Payment.paid_at >= start, Payment.paid_at < end))
        )
        return result.scalar() or 0

    async def _calc_month_unpaid(self, start: datetime, end: datetime) -> float:
        result = await self.db.execute(
            select(func.coalesce(func.sum(BusinessDocument.unpaid_amount), 0)).where(
                _report_order_scope(),
                BusinessDocument.order_date >= start.date(),
                BusinessDocument.order_date <= end.date(),
            )
        )
        return result.scalar() or 0

    async def _count_tasks(self, model, statuses: list[str]) -> int:
        result = await self.db.execute(
            select(func.count()).select_from(model).where(model.status.in_(statuses))
        )
        return result.scalar() or 0

    async def _count_overdue_orders(self) -> int:
        now = _business_now_naive()
        result = await self.db.execute(
            select(func.count()).select_from(BusinessDocument).where(
                and_(
                    BusinessDocument.deleted_at.is_(None),
                    BusinessDocument.doc_type == "order",
                    BusinessDocument.status.in_(["confirmed", "in_progress", "in_production", "in_installation"]),
                    BusinessDocument.delivery_deadline < now,
                )
            )
        )
        return result.scalar() or 0

    async def _customer_debt_ranking(self, limit: int = 10) -> list:
        """All confirmed order balances, counted once regardless of contracts."""
        result = await self.db.execute(
            select(BusinessDocument.customer_id, func.sum(BusinessDocument.unpaid_amount))
            .where(_report_order_scope(), BusinessDocument.unpaid_amount > 0)
            .group_by(BusinessDocument.customer_id)
        )
        debt_map = {row[0]: float(row[1]) for row in result.all()}

        rows = sorted(debt_map.items(), key=lambda kv: kv[1], reverse=True)[:limit]
        ranking = []
        if rows:
            customer_ids = [cid for cid, _ in rows]
            c_result = await self.db.execute(
                select(Customer).where(Customer.id.in_(set(customer_ids)))
            )
            customer_map = {c.id: c for c in c_result.scalars().all()}
            for customer_id, debt in rows:
                c = customer_map.get(customer_id)
                ranking.append({
                    "customer_id": str(customer_id),
                    "customer_name": c.name if c else "未知",
                    "debt_amount": float(debt),
                })
        return ranking

    async def _list_orders_in_range(self, start: datetime, end: datetime) -> list[BusinessDocument]:
        end_date = end.date() if end.time() == time.min else end.date() + timedelta(days=1)
        result = await self.db.execute(
            select(BusinessDocument).where(
                _report_order_scope(),
                BusinessDocument.order_date >= start.date(),
                BusinessDocument.order_date < end_date,
            ).order_by(
                BusinessDocument.order_date.desc().nullslast(),
                BusinessDocument.created_at.desc(),
            )
        )
        return list(result.scalars().all())

    async def _list_payments_in_range(self, start: datetime, end: datetime) -> list[Payment]:
        end_at = end if end.time() == time.min else datetime.combine(end.date() + timedelta(days=1), time.min)
        result = await self.db.execute(
            select(Payment).where(
                and_(Payment.active(), Payment.paid_at >= start, Payment.paid_at < end_at)
            ).order_by(Payment.paid_at.desc())
        )
        return list(result.scalars().all())

    async def _count_new_customers(self, start: datetime, end: datetime) -> int:
        result = await self.db.execute(
            select(func.count()).select_from(Customer).where(
                and_(Customer.deleted_at.is_(None), Customer.created_at >= start, Customer.created_at <= end)
            )
        )
        return result.scalar() or 0
