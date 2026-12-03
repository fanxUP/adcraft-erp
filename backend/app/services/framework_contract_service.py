from uuid import UUID
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.permissions import PERM_ORDER_VIEW_PRICE, user_has_permission
from app.models.contract import Contract
from app.models.user import User
from app.models.framework_contract import FrameworkContractProject
from app.repositories.framework_contract_repo import FrameworkContractProjectRepository
from app.services.business_document_service import BusinessDocumentService


class FrameworkContractService:
    def __init__(self, db: AsyncSession, viewer: User | None = None):
        self.db = db
        self.viewer = viewer
        self.repo = FrameworkContractProjectRepository(db)

    @property
    def can_view_order_price(self) -> bool:
        """Project amount and linked order amounts need explicit visibility."""
        return self.viewer is None or user_has_permission(self.viewer, PERM_ORDER_VIEW_PRICE)

    def _redact_financial_fields(self, data: dict) -> dict:
        if self.can_view_order_price:
            return data
        return {
            key: value
            for key, value in data.items()
            if key not in {"project_amount", "paid_amount", "unpaid_amount"}
        }

    def _to_response(self, project) -> dict:
        return {
            "id": str(project.id),
            "contract_id": str(project.contract_id),
            "customer_id": str(project.customer_id),
            "customer_name": project.customer_name,
            "department": project.department,
            "project_name": project.project_name,
            "project_amount": float(project.project_amount) if project.project_amount else 0,
            "remark": project.remark,
            "attachment_path": project.attachment_path,
            "attachment_name": project.attachment_name,
            "created_at": project.created_at.isoformat() if project.created_at else None,
        }

    def _to_detail(self, project) -> dict:
        base = self._to_response(project)
        all_docs = project.documents or []
        base.update({
            "source": "订单" if all_docs else "",
            "documents": [BusinessDocumentService._to_ref(d, viewer=self.viewer) for d in all_docs],
            "orders": [
                BusinessDocumentService._to_ref(d, viewer=self.viewer)
                for d in all_docs
                if d.doc_type == "order"
            ],
        })
        return base

    def _combine_document_ids(self, data: dict) -> list[UUID]:
        """Extract order_ids from the payload. Supports both order_ids and document_ids keys."""
        if "document_ids" in data:
            raw = data.pop("document_ids", [])
            return [UUID(did) for did in (raw or [])]
        order_ids = data.pop("order_ids", [])
        return [UUID(oid) for oid in (order_ids or [])]

    async def _validate_order_ids(self, document_ids: list[UUID]) -> None:
        """Ensure all document IDs belong to orders, not quotes."""
        if not document_ids:
            return
        from sqlalchemy import select, func
        from app.models.business_document import BusinessDocument
        result = await self.db.execute(
            select(BusinessDocument.id, BusinessDocument.doc_type)
            .where(BusinessDocument.id.in_(document_ids))
        )
        docs = {str(row[0]): row[1] for row in result.all()}
        for did in document_ids:
            dt = docs.get(str(did))
            if dt == "quote":
                raise ValueError(f"不允许将报价单关联到合同: {did}")
            if dt is None:
                raise ValueError(f"单据不存在: {did}")
            if dt != "order":
                raise ValueError(f"仅允许关联订单，不支持: {dt}")

    async def list_projects(self, contract_id: UUID, page: int, page_size: int) -> tuple[list, int]:
        skip = (page - 1) * page_size
        projects, total = await self.repo.list_by_contract(contract_id, skip=skip, limit=page_size)
        result = [self._to_detail(p) for p in projects]

        # 批量计算已收/未收金额
        pids = [p.id for p in projects]
        paid_map = await self._batch_project_paid_amounts(pids) if pids else {}
        for project, item in zip(projects, result):
            paid = paid_map.get(project.id, 0.0)
            item["paid_amount"] = paid
            item["unpaid_amount"] = max(0, item["project_amount"] - paid)

        return [self._redact_financial_fields(item) for item in result], total

    async def _batch_project_paid_amounts(self, project_ids: list[UUID]) -> dict[UUID, float]:
        """批量计算框架合同项目的已收金额（分配事实优先）。

        新收款通过 ``payment_allocations`` 归属合同/订单；没有分配记录
        的旧收款才按项目关联订单兜底。作废收款始终排除。
        """
        if not project_ids:
            return {}
        from sqlalchemy import exists, func, select, union_all
        from app.models.framework_contract import FrameworkContractProjectDocument
        from app.models.payment import Payment, PaymentAllocation

        allocation_rows = (
            select(
                FrameworkContractProjectDocument.project_id.label("project_id"),
                PaymentAllocation.allocated_amount.label("amount"),
            )
            .select_from(FrameworkContractProjectDocument)
            .join(
                PaymentAllocation,
                PaymentAllocation.document_id == FrameworkContractProjectDocument.document_id,
            )
            .join(Payment, Payment.id == PaymentAllocation.payment_id)
            .join(
                FrameworkContractProject,
                FrameworkContractProject.id == FrameworkContractProjectDocument.project_id,
            )
            .where(
                FrameworkContractProjectDocument.project_id.in_(project_ids),
                PaymentAllocation.contract_id == FrameworkContractProject.contract_id,
                Payment.active(),
            )
        )
        allocation_exists = ~exists(
            select(PaymentAllocation.id).where(
                PaymentAllocation.payment_id == Payment.id
            )
        )
        legacy_rows = (
            select(
                FrameworkContractProjectDocument.project_id.label("project_id"),
                Payment.amount.label("amount"),
            )
            .select_from(FrameworkContractProjectDocument)
            .join(Payment, Payment.document_id == FrameworkContractProjectDocument.document_id)
            .where(
                FrameworkContractProjectDocument.project_id.in_(project_ids),
                Payment.active(),
                allocation_exists,
            )
        )
        source_rows = union_all(allocation_rows, legacy_rows).subquery()
        result = await self.db.execute(
            select(
                source_rows.c.project_id,
                func.coalesce(func.sum(source_rows.c.amount), 0),
            )
            .group_by(source_rows.c.project_id)
        )
        return {row[0]: float(row[1]) for row in result.all()}

    async def get_project(self, project_id: UUID) -> dict | None:
        project = await self.repo.get_by_id(project_id)
        if not project:
            return None
        result = self._to_detail(project)
        paid_map = await self._batch_project_paid_amounts([project_id])
        paid = paid_map.get(project.id, 0.0)
        result["paid_amount"] = paid
        result["unpaid_amount"] = max(0, result["project_amount"] - paid)
        return self._redact_financial_fields(result)

    async def _validate_contract_is_framework(self, contract_id: UUID) -> None:
        """框架合同项目只能挂在框架合同下；普通合同（制作/采购等）订单应走 contract_documents 直连。"""
        contract = await self.db.get(
            Contract, contract_id, with_for_update=True, populate_existing=True,
        )
        if not contract or contract.deleted_at is not None:
            raise ValueError("合同不存在")
        if contract.contract_type != "框架合同":
            raise ValueError("仅框架合同支持添加项目，普通合同的订单请在合同编辑中直接关联")

    async def create_project(self, data: dict) -> dict:
        data["contract_id"] = UUID(data["contract_id"])
        data["customer_id"] = UUID(data["customer_id"])
        await self._validate_contract_is_framework(data["contract_id"])
        data["document_ids"] = self._combine_document_ids(data)
        await self._validate_order_ids(data["document_ids"])

        project = await self.repo.create(data)
        project = await self.repo.get_by_id(project.id)
        await self._sync_contract_total(project.contract_id)
        result = self._to_detail(project)
        result["paid_amount"] = 0.0
        result["unpaid_amount"] = result["project_amount"]
        return self._redact_financial_fields(result)

    async def update_project(self, project_id: UUID, data: dict) -> dict:
        snapshot = await self.repo.get_by_id(project_id)
        if not snapshot:
            raise ValueError("框架合同项目不存在")

        contract = await self.db.get(
            Contract, snapshot.contract_id, with_for_update=True, populate_existing=True,
        )
        if not contract or contract.deleted_at is not None:
            raise ValueError("框架合同不存在或已删除")
        project_query = (
            select(FrameworkContractProject)
            .where(
                FrameworkContractProject.id == project_id,
                FrameworkContractProject.deleted_at.is_(None),
            )
            .options(selectinload(FrameworkContractProject.documents))
            .with_for_update()
            .execution_options(populate_existing=True)
        )
        project = await self.db.scalar(project_query)
        if not project or project.contract_id != contract.id:
            raise ValueError("框架合同项目关联已变化，请刷新后重试")

        has_doc_update = any(k in data for k in ("document_ids", "order_ids"))
        if has_doc_update:
            data["document_ids"] = self._combine_document_ids(data)
            await self._validate_order_ids(data["document_ids"])

        project = await self.repo.update(project, data)
        project = await self.repo.get_by_id(project.id)
        await self._sync_contract_total(project.contract_id)
        result = self._to_detail(project)
        paid_map = await self._batch_project_paid_amounts([project_id])
        paid = paid_map.get(project.id, 0.0)
        result["paid_amount"] = paid
        result["unpaid_amount"] = max(0, result["project_amount"] - paid)
        return self._redact_financial_fields(result)

    async def delete_project(self, project_id: UUID) -> bool:
        snapshot = await self.repo.get_by_id(project_id)
        if not snapshot:
            return False
        contract = await self.db.get(
            Contract, snapshot.contract_id, with_for_update=True, populate_existing=True,
        )
        if not contract or contract.deleted_at is not None:
            return False
        project = await self.db.get(
            FrameworkContractProject, project_id,
            with_for_update=True, populate_existing=True,
        )
        if not project or project.deleted_at is not None or project.contract_id != contract.id:
            return False
        cid = contract.id
        await self.repo.soft_delete(project)
        await self._sync_contract_total(cid)
        return True

    async def _sync_contract_total(self, contract_id: UUID) -> None:
        """同步合同总金额 = 所有项目金额之和"""
        from sqlalchemy import select, func
        from app.models.framework_contract import FrameworkContractProject
        from app.models.contract import Contract

        # Non-key financial updates need not conflict with the key-share lock
        # held by a concurrently inserted child project's foreign key.
        contract = await self.db.get(Contract, contract_id, with_for_update={"key_share": True})
        result = await self.db.execute(
            select(func.coalesce(func.sum(FrameworkContractProject.project_amount), 0))
            .where(
                FrameworkContractProject.contract_id == contract_id,
                FrameworkContractProject.deleted_at.is_(None),
            )
        )
        total = float(result.scalar())

        if contract:
            contract.total_amount = total
            from app.services.contract_service import ContractService
            paid = await ContractService(self.db)._calc_paid_amount(contract_id)
            contract.paid_amount = paid
            contract.unpaid_amount = max(0, total - paid)
            await self.db.flush()

    async def update_attachment(self, project_id: UUID, path: str | None, name: str | None) -> dict:
        project = await self.repo.get_by_id(project_id)
        if not project:
            raise ValueError("框架合同项目不存在")
        project.attachment_path = path
        project.attachment_name = name
        await self.db.flush()
        return self._redact_financial_fields(self._to_detail(project))
