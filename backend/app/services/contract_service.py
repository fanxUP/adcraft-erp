from datetime import date, datetime
from uuid import UUID
from zoneinfo import ZoneInfo
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.permissions import PERM_ORDER_VIEW_PRICE, user_has_permission
from app.models.user import User
from app.repositories.contract_repo import ContractRepository
from app.repositories.payment_repo import active_unambiguous_contract_links
from app.schemas.contract import ContractListResponse, ContractDetailResponse
from app.services.number_generator import generate_contract_no
from app.services.business_document_service import BusinessDocumentService
from app.domain.presentation import make_contract_status_view


_BUSINESS_TZ = ZoneInfo("Asia/Shanghai")


def _business_today() -> date:
    """业务日期：北京时间今天（服务器为 UTC，直接 date.today() 在凌晨会差一天）。"""
    return datetime.now(_BUSINESS_TZ).date()


class ContractService:
    def __init__(self, db: AsyncSession, viewer: User | None = None):
        self.db = db
        self.viewer = viewer
        self.repo = ContractRepository(db)

    @property
    def can_view_order_price(self) -> bool:
        """Contract amounts are visible only with the explicit price grant."""
        return self.viewer is None or user_has_permission(self.viewer, PERM_ORDER_VIEW_PRICE)

    def _redact_financial_fields(self, data: dict) -> dict:
        if self.can_view_order_price:
            return data
        return {
            key: value
            for key, value in data.items()
            if key not in {"total_amount", "paid_amount", "unpaid_amount", "project_amount"}
        }

    async def _calc_paid_amount(self, contract_id: UUID) -> float:
        """计算合同已收金额，并兼容历史订单级收款。

        新收款以 ``payment_allocations`` 为准；没有分配记录的历史 Payment
        才通过合同-订单关系兜底计算。这样订单重新关联合同时不会把已经
        归属明确的收款重复计入，也不会让历史数据在迁移前消失。
        """
        from sqlalchemy import exists, func, select
        from app.models.payment import Payment, PaymentAllocation

        allocation_total = (
            select(func.coalesce(func.sum(PaymentAllocation.allocated_amount), 0))
            .select_from(PaymentAllocation)
            .join(Payment, Payment.id == PaymentAllocation.payment_id)
            .where(
                PaymentAllocation.contract_id == contract_id,
                Payment.active(),
            )
            .scalar_subquery()
        )
        unique_links = active_unambiguous_contract_links()
        legacy_total = (
            select(func.coalesce(func.sum(Payment.amount), 0))
            .select_from(Payment)
            .join(
                unique_links,
                unique_links.c.document_id == Payment.document_id,
            )
            .where(
                Payment.active(),
                ~exists(
                    select(PaymentAllocation.id).where(
                        PaymentAllocation.payment_id == Payment.id
                    )
                ),
                unique_links.c.contract_id == contract_id,
            )
            .scalar_subquery()
        )
        result = await self.db.execute(select(allocation_total + legacy_total))
        return float(result.scalar() or 0)

    async def _batch_paid_amounts(self, contract_ids: list[UUID]) -> dict[UUID, float]:
        """批量计算多个合同的已收金额"""
        if not contract_ids:
            return {}
        from sqlalchemy import exists, func, select, union_all
        from app.models.payment import Payment, PaymentAllocation

        allocation_rows = (
            select(
                PaymentAllocation.contract_id.label("contract_id"),
                PaymentAllocation.allocated_amount.label("amount"),
            )
            .select_from(PaymentAllocation)
            .join(Payment, Payment.id == PaymentAllocation.payment_id)
            .where(
                PaymentAllocation.contract_id.in_(contract_ids),
                Payment.active(),
            )
        )
        allocation_exists = ~exists(
            select(PaymentAllocation.id).where(
                PaymentAllocation.payment_id == Payment.id
            )
        )
        unique_links = active_unambiguous_contract_links()
        legacy_rows = (
            select(
                unique_links.c.contract_id,
                Payment.id.label("payment_id"),
                Payment.amount.label("amount"),
            )
            .select_from(Payment)
            .join(unique_links, unique_links.c.document_id == Payment.document_id)
            .where(
                unique_links.c.contract_id.in_(contract_ids),
                Payment.active(),
                allocation_exists,
            )
        ).subquery("legacy_contract_receipts")
        source_rows = union_all(
            allocation_rows,
            select(
                legacy_rows.c.contract_id,
                legacy_rows.c.amount,
            ),
        ).subquery()
        result = await self.db.execute(
            select(
                source_rows.c.contract_id,
                func.coalesce(func.sum(source_rows.c.amount), 0),
            )
            .group_by(source_rows.c.contract_id)
        )
        return {row[0]: float(row[1]) for row in result.all()}

    async def _calc_framework_total(self, contract_id: UUID) -> float:
        """计算框架合同的金额 = 所有子项目金额之和"""
        from sqlalchemy import select, func
        from app.models.framework_contract import FrameworkContractProject

        result = await self.db.execute(
            select(func.coalesce(func.sum(FrameworkContractProject.project_amount), 0))
            .where(
                FrameworkContractProject.contract_id == contract_id,
                FrameworkContractProject.deleted_at.is_(None),
            )
        )
        return float(result.scalar())

    async def _batch_framework_totals(self, contract_ids: list[UUID]) -> dict[UUID, float]:
        """批量计算多个框架合同的金额"""
        if not contract_ids:
            return {}
        from sqlalchemy import select, func
        from app.models.framework_contract import FrameworkContractProject

        result = await self.db.execute(
            select(
                FrameworkContractProject.contract_id,
                func.coalesce(func.sum(FrameworkContractProject.project_amount), 0),
            )
            .where(
                FrameworkContractProject.contract_id.in_(contract_ids),
                FrameworkContractProject.deleted_at.is_(None),
            )
            .group_by(FrameworkContractProject.contract_id)
        )
        return {row[0]: float(row[1]) for row in result.all()}

    @staticmethod
    def _to_day(v):
        """datetime/date 统一转 date（in-memory 新对象是 date，DB 读出是 datetime）。
        非日期值（如 None/MagicMock）返回 None。"""
        if isinstance(v, datetime):
            return v.date()
        if isinstance(v, date):
            return v
        return None

    def _auto_status_for(self, contract, paid: float, total: float | None = None) -> str | None:
        """按「结束日期为主、收款为次」判定目标状态：
        - 已完成：已过结束日期 且 已收满款（无结束日期则只看收款）
        - 已生效：已过生效日期；或曾为生效/已完成而条件不再满足时回归已生效
        返回 None 表示维持现状。"""
        today = _business_today()
        end_day = self._to_day(contract.end_date)
        start_day = self._to_day(contract.start_date)
        if contract.status in ("cancelled", "terminated"):
            return None
        total = float(contract.total_amount or 0) if total is None else total
        fully_paid = total > 0 and paid >= total

        # 完成判定：结束日期为主、收款为次 —— 需同时满足
        completed = fully_paid and (end_day is None or today > end_day)
        if completed:
            return "completed"

        # 未完成：超过生效日期则已生效（结束日期未到、或已过结束日期但未收满均归此）
        if start_day is not None and today >= start_day:
            return "active"
        if contract.status in ("active", "completed"):
            return "active"  # 保持生效中 / 条件不再满足时从已完成回归
        return None

    async def _sync_auto_status(self, contracts: list) -> bool:
        """按「结束日期为主、收款为次」规则同步合同状态：
        完成 = 已收满款 且 已过结束日期（取两者较晚；无结束日期只看收款）。
        支持从 completed 回归 active（结束日期未到但已收满时）。"""
        if not contracts:
            return False
        paid_map = await self._batch_paid_amounts([c.id for c in contracts])
        totals = await self._batch_framework_totals([c.id for c in contracts])
        changed = False
        for c in contracts:
            target = self._auto_status_for(c, paid_map.get(c.id, 0.0), totals.get(c.id, float(c.total_amount or 0)))
            if target and c.status != target:
                c.status = target
                changed = True
        if changed:
            await self.db.flush()
        return changed

    def _to_response(self, contract) -> dict:
        d = ContractListResponse.model_validate(contract).model_dump(mode="json")
        docs = contract.documents or []
        departments = list({d.department for d in docs if d.department})
        d["department"] = "、".join(departments) if departments else ""
        d["source"] = "订单" if docs else ""
        d["status_view"] = make_contract_status_view(contract.status).model_dump(mode="json")
        return d

    def _project_financials(self, response, contract, paid, total):
        response["total_amount"] = total
        response["paid_amount"] = paid
        response["unpaid_amount"] = max(0, total - paid)
        response["status"] = self._auto_status_for(contract, paid, total) or contract.status
        response["status_view"] = make_contract_status_view(response["status"]).model_dump(mode="json")
        return self._redact_financial_fields(response)

    def _to_detail(self, contract) -> dict:
        d = ContractDetailResponse.model_validate(contract).model_dump(mode="json")
        docs = contract.documents or []
        departments = list({d.department for d in docs if d.department})
        d["department"] = "、".join(departments) if departments else ""
        d["source"] = "订单" if docs else ""
        d["status_view"] = make_contract_status_view(contract.status).model_dump(mode="json")
        d["documents"] = [BusinessDocumentService._to_ref(doc, viewer=self.viewer) for doc in docs]
        d["orders"] = [
            BusinessDocumentService._to_ref(doc, viewer=self.viewer)
            for doc in docs
            if doc.doc_type == "order"
        ]
        return d

    async def list_contracts(
        self, page: int, page_size: int, status: str | None = None,
        keyword: str | None = None, customer_id: str | None = None,
        contract_type: str | None = None,
        exclude_contract_type: str | None = None,
    ) -> tuple[list, int]:
        skip = (page - 1) * page_size
        contracts, total = await self.repo.list_contracts(
            skip=skip, limit=page_size, status=status, keyword=keyword, customer_id=customer_id,
            contract_type=contract_type, exclude_contract_type=exclude_contract_type,
            business_day=_business_today(),
        )


        # Batch-calculate paid_amount and framework totals for all contracts in this page
        cids = [c.id for c in contracts]
        paid_map = await self._batch_paid_amounts(cids)
        # 所有合同：金额 = 子项目合计（无子项目则用合同自身金额）
        all_ids = [c.id for c in contracts]
        fw_total_map = await self._batch_framework_totals(all_ids) if all_ids else {}
        result = []
        for c in contracts:
            resp = self._to_response(c)
            paid = paid_map.get(c.id, 0.0)
            result.append(self._project_financials(resp, c, paid, fw_total_map.get(c.id, resp["total_amount"])))
        return result, total

    async def list_orders_without_contract(
        self, page: int, page_size: int, keyword: str | None = None
    ) -> tuple[list, int]:
        """未被任何合同/框架合同项目关联的订单（用于「未建立合同订单」列表）。"""
        skip = (page - 1) * page_size
        docs, total = await self.repo.list_orders_without_contract(
            skip=skip, limit=page_size, keyword=keyword
        )
        result = []
        for d in docs:
            item = BusinessDocumentService._to_ref(d, viewer=self.viewer)
            item["customer_id"] = str(d.customer_id) if d.customer_id else None
            item["created_at"] = d.created_at.isoformat() if d.created_at else None
            result.append(item)
        return result, total

    async def _load_linkable_orders(self, uids: list[UUID], contract_id: UUID) -> list[UUID]:
        """校验并返回可关联的订单 id（跳过目标合同已关联的，拒绝已关联其他合同/框架项目的）。

        只统计未删除合同/框架项目的关联：软删除合同不再占用订单。
        """
        from sqlalchemy import select
        from app.models.business_document import BusinessDocument
        from app.models.contract import Contract, ContractDocument
        from app.models.framework_contract import FrameworkContractProject, FrameworkContractProjectDocument

        result = await self.db.execute(
            select(BusinessDocument).where(
                BusinessDocument.id.in_(uids),
                BusinessDocument.deleted_at.is_(None),
                BusinessDocument.doc_type == "order",
                BusinessDocument.status != "cancelled",
            )
        )
        docs = result.scalars().all()
        found = {d.id for d in docs}
        missing = [u for u in uids if u not in found]
        if missing:
            raise ValueError(f"订单不存在、已删除或已取消: {[str(m) for m in missing]}")

        # 已关联到其他（未删除）合同
        other = await self.db.execute(
            select(ContractDocument.document_id)
            .join(Contract, Contract.id == ContractDocument.contract_id)
            .where(
                ContractDocument.document_id.in_(uids),
                ContractDocument.contract_id != contract_id,
                Contract.deleted_at.is_(None),
            )
        )
        other_linked = {row for row in other.scalars().all()}
        if other_linked:
            raise ValueError(f"订单已关联其他合同: {[str(o) for o in other_linked]}")

        # 已关联到其他框架合同的子项目（未删除）
        fw_other = await self.db.execute(
            select(FrameworkContractProjectDocument.document_id)
            .join(FrameworkContractProject, FrameworkContractProject.id == FrameworkContractProjectDocument.project_id)
            .where(
                FrameworkContractProjectDocument.document_id.in_(uids),
                FrameworkContractProject.contract_id != contract_id,
                FrameworkContractProject.deleted_at.is_(None),
            )
        )
        fw_other_linked = {row for row in fw_other.scalars().all()}
        if fw_other_linked:
            raise ValueError(f"订单已关联其他框架合同: {[str(o) for o in fw_other_linked]}")

        # 跳过目标合同已关联的（幂等）：contract_documents + 目标框架合同的子项目
        target = await self.db.execute(
            select(ContractDocument.document_id).where(
                ContractDocument.contract_id == contract_id,
                ContractDocument.document_id.in_(uids),
            )
        )
        target_linked = {row for row in target.scalars().all()}

        fw_target = await self.db.execute(
            select(FrameworkContractProjectDocument.document_id)
            .join(FrameworkContractProject, FrameworkContractProject.id == FrameworkContractProjectDocument.project_id)
            .where(
                FrameworkContractProjectDocument.document_id.in_(uids),
                FrameworkContractProject.contract_id == contract_id,
                FrameworkContractProject.deleted_at.is_(None),
            )
        )
        target_linked |= {row for row in fw_target.scalars().all()}
        return [u for u in uids if u not in target_linked]

    async def link_orders_to_contract(self, contract_id: UUID, order_ids: list[str]) -> dict:
        """把订单加入框架合同：自动为每个订单创建子项目并关联（普通合同不支持）。"""
        from app.models.contract import Contract

        contract = await self.db.get(
            Contract, contract_id, with_for_update=True, populate_existing=True,
        )
        if not contract or contract.deleted_at is not None:
            raise ValueError("合同不存在")
        if contract.contract_type != "框架合同":
            raise ValueError("普通合同请通过「新建合同」关联订单")

        uids = [UUID(oid) for oid in order_ids]
        linkable = await self._load_linkable_orders(uids, contract_id)
        if linkable:
            for oid in linkable:
                await self._add_order_as_project(contract, oid)
        contract = await self.repo.get_by_id(contract.id)
        # 自动推进状态
        await self._sync_auto_status([contract])
        result = self._to_detail(contract)
        result["total_amount"] = await self._calc_framework_total(contract.id)
        result["paid_amount"] = await self._calc_paid_amount(contract.id)
        result["unpaid_amount"] = max(0, result["total_amount"] - result["paid_amount"])
        return self._redact_financial_fields(result)

    async def _add_order_as_project(self, contract, order_id: UUID) -> None:
        """把订单作为子项目加入框架合同（复用框架项目服务：建子项目 + 关联订单 + 同步合同金额）。"""
        from sqlalchemy import select
        from app.models.business_document import BusinessDocument
        from app.services.framework_contract_service import FrameworkContractService

        result = await self.db.execute(
            select(BusinessDocument).where(BusinessDocument.id == order_id).with_for_update().execution_options(populate_existing=True)
        )
        order = result.scalar_one_or_none()
        if not order:
            return
        if contract.customer_id and order.customer_id != contract.customer_id:
            raise ValueError("订单客户与框架合同不一致")
        fw_service = FrameworkContractService(self.db)
        await fw_service.create_project({
            "contract_id": str(contract.id),
            "customer_id": str(contract.customer_id or order.customer_id),
            "customer_name": contract.customer_name or order.customer_name,
            "department": order.department,
            "project_name": order.project_name,
            "project_amount": float(order.total_amount or 0),
            "order_ids": [str(order.id)],
        })

    async def get_contract(self, contract_id: UUID) -> dict | None:
        contract = await self.repo.get_by_id(contract_id)
        if not contract:
            return None
        result = self._to_detail(contract)
        totals = await self._batch_framework_totals([contract_id])
        return self._project_financials(result, contract, await self._calc_paid_amount(contract_id),
                                        totals.get(contract_id, result["total_amount"]))

    def _combine_document_ids(self, data: dict) -> list[UUID]:
        """Extract order_ids from the payload. Supports both order_ids and document_ids keys."""
        if "document_ids" in data:
            raw = data.pop("document_ids", [])
            return [UUID(did) for did in (raw or [])]
        order_ids = data.pop("order_ids", [])
        return [UUID(oid) for oid in (order_ids or [])]

    async def create_contract(self, data: dict) -> dict:
        data["contract_no"] = await generate_contract_no(self.db)
        if "order_ids" in data or "document_ids" in data:
            data["document_ids"] = self._combine_document_ids(data)
        if data.get("customer_id"):
            data["customer_id"] = UUID(data["customer_id"])
        # Convert date strings to date objects
        for field in ("sign_date", "start_date", "end_date"):
            val = data.get(field)
            if isinstance(val, str):
                try:
                    data[field] = date.fromisoformat(val)
                except ValueError:
                    data[field] = datetime.fromisoformat(val).date()

        contract = await self.repo.create(data)
        # Re-fetch to load secondary relationships (documents)
        contract = await self.repo.get_by_id(contract.id)
        # 自动推进状态：超过生效/结束日期自动跳转
        await self._sync_auto_status([contract])
        result = self._to_detail(contract)
        result["paid_amount"] = await self._calc_paid_amount(contract.id)
        result["unpaid_amount"] = max(0, result["total_amount"] - result["paid_amount"])
        return self._redact_financial_fields(result)

    async def update_contract(self, contract_id: UUID, data: dict) -> dict:
        from app.models.contract import Contract

        contract = await self.db.get(
            Contract, contract_id, with_for_update=True, populate_existing=True,
        )
        if not contract or contract.deleted_at is not None:
            raise ValueError("合同不存在")

        # Handle document_ids update (also support backward-compat order_ids/quote_ids)
        has_doc_update = any(k in data for k in ("document_ids", "order_ids"))
        if has_doc_update:
            data["document_ids"] = self._combine_document_ids(data)

        if data.get("customer_id"):
            data["customer_id"] = UUID(data["customer_id"])
        # Convert date strings to date objects
        for field in ("sign_date", "start_date", "end_date"):
            val = data.get(field)
            if isinstance(val, str):
                try:
                    data[field] = date.fromisoformat(val)
                except ValueError:
                    data[field] = datetime.fromisoformat(val).date()

        contract = await self.repo.update(contract, data)
        # Re-fetch to load secondary relationships after updates
        contract = await self.repo.get_by_id(contract.id)
        # 自动推进状态：修改日期后按新日期重新判定
        await self._sync_auto_status([contract])
        result = self._to_detail(contract)
        result["paid_amount"] = await self._calc_paid_amount(contract_id)
        result["unpaid_amount"] = max(0, result["total_amount"] - result["paid_amount"])
        return self._redact_financial_fields(result)

    async def update_attachment(self, contract_id: UUID, path: str | None, name: str | None) -> dict:
        contract = await self.repo.get_by_id(contract_id)
        if not contract:
            raise ValueError("合同不存在")
        contract.attachment_path = path
        contract.attachment_name = name
        await self.db.flush()
        return self._redact_financial_fields(self._to_detail(contract))

    async def delete_contract(self, contract_id: UUID) -> bool:
        from sqlalchemy import select
        from app.models.contract import Contract
        from app.models.payment import Payment, PaymentAllocation

        contract = await self.db.get(Contract, contract_id, with_for_update=True, populate_existing=True)
        if not contract or contract.deleted_at is not None:
            return False
        if await self.db.scalar(select(Payment.id).join(PaymentAllocation).where(
            PaymentAllocation.contract_id == contract_id,
            Payment.bank_ledger_entry_id.is_not(None), Payment.active(),
        ).limit(1)):
            raise ValueError("合同还有银行流水关联，请先在应收管理解除关联")
        await self.repo.soft_delete(contract)
        return True
