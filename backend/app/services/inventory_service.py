from uuid import UUID
from decimal import Decimal
from datetime import datetime
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import select

from app.repositories.inventory_repo import InventoryRepository
from app.models.inventory import InventoryItem


class InventoryService:
    def __init__(self, db: AsyncSession):
        self.db = db
        self.repo = InventoryRepository(db)

    async def list_items(self, page: int, page_size: int, keyword: str | None = None,
                         category: str | None = None) -> tuple[list, int]:
        skip = (page - 1) * page_size
        items, total = await self.repo.list_items(skip, page_size, keyword, category)
        return [self._item_to_dict(i) for i in items], total

    async def get_item(self, item_id: UUID) -> dict | None:
        item = await self.repo.get_by_id(item_id)
        if not item:
            return None
        return self._item_to_dict(item)

    async def create_item(self, data: dict) -> dict:
        item = await self.repo.create(data)
        return self._item_to_dict(item)

    async def update_item(self, item_id: UUID, data: dict) -> dict:
        item = await self.repo.get_by_id(item_id)
        if not item:
            raise ValueError("库存物料不存在")
        item = await self.repo.update(item, data)
        return self._item_to_dict(item)

    async def list_records(self, page: int, page_size: int, item_id: UUID | None = None,
                           record_type: str | None = None) -> tuple[list, int]:
        skip = (page - 1) * page_size
        records, total = await self.repo.list_records(skip, page_size, item_id, record_type)
        result = []
        for r in records:
            item_name = await self._item_name(r.item_id)
            result.append(self._record_to_dict(r, item_name))
        return result, total

    async def stock_in(self, data: dict) -> dict:
        """入库"""
        item_id = UUID(data["item_id"])
        qty = Decimal(str(data["quantity"]))
        unit_cost = Decimal(str(data.get("unit_cost", 0)))
        total_cost = qty * unit_cost

        # 向后兼容：接受 order_id 参数，映射到 document_id
        doc_id = data.get("document_id") or data.get("order_id")

        item = await self.repo.get_by_id(item_id, lock=True)
        if not item:
            raise ValueError("库存物料不存在")
        record_data = {
            "item_id": item_id, "record_type": "in",
            "quantity": float(qty), "unit_cost": float(unit_cost),
            "total_cost": float(total_cost),
            "document_id": UUID(doc_id) if doc_id else None,
            "remark": data.get("remark"),
            "operated_at": datetime.now(),
        }
        record = await self.repo.create_record(record_data)

        item.quantity = Decimal(str(item.quantity)) + qty
        item.unit_cost = unit_cost
        await self.db.flush()

        item_name = await self._item_name(item_id)
        return self._record_to_dict(record, item_name)

    async def stock_out(self, data: dict) -> dict:
        """出库"""
        item_id = UUID(data["item_id"])
        qty = Decimal(str(data["quantity"]))

        item = await self.repo.get_by_id(item_id, lock=True)
        if not item:
            raise ValueError("库存物料不存在")
        if not qty.is_finite() or qty <= 0 or qty != qty.quantize(Decimal("0.001")):
            raise ValueError("出库数量必须为正数且最多三位小数")
        if Decimal(str(item.quantity)) < qty:
            raise ValueError("库存不足")

        unit_cost = Decimal(str(item.unit_cost))
        total_cost = qty * unit_cost

        # 向后兼容：接受 order_id 参数，映射到 document_id
        doc_id = data.get("document_id") or data.get("order_id")

        record_data = {
            **({"id": data["record_id"]} if data.get("record_id") else {}),
            "operator": data.get("operator"),
            "item_id": item_id, "record_type": "out",
            "quantity": float(qty), "unit_cost": float(unit_cost),
            "total_cost": float(total_cost),
            "document_id": UUID(doc_id) if doc_id else None,
            "remark": data.get("remark"),
            "operated_at": datetime.now(),
        }
        record = await self.repo.create_record(record_data)

        item.quantity = float(Decimal(str(item.quantity)) - qty)
        await self.db.flush()

        item_name = await self._item_name(item_id)
        return self._record_to_dict(record, item_name)

    async def _item_name(self, item_id: UUID) -> str | None:
        result = await self.db.execute(select(InventoryItem.material_name).where(InventoryItem.id == item_id))
        return result.scalar_one_or_none()

    def _item_to_dict(self, i) -> dict:
        return {
            "id": str(i.id), "material_name": i.material_name,
            "material_unit": i.material_unit,
            "category": i.category, "spec": i.spec,
            "quantity": float(i.quantity),
            "min_quantity": float(i.min_quantity),
            "unit_cost": float(i.unit_cost),
            "remark": i.remark,
            "created_at": i.created_at.isoformat() if i.created_at else None,
        }

    def _record_to_dict(self, r, item_name: str | None = None) -> dict:
        return {
            "id": str(r.id), "item_id": str(r.item_id),
            "item_name": item_name, "record_type": r.record_type,
            "quantity": float(r.quantity),
            "unit_cost": float(r.unit_cost),
            "total_cost": float(r.total_cost),
            "document_id": str(r.document_id) if r.document_id else None,
            "order_id": str(r.document_id) if r.document_id else None,  # 向后兼容
            "remark": r.remark,
            "operated_at": r.operated_at.isoformat() if r.operated_at else None,
            "created_at": r.created_at.isoformat() if r.created_at else None,
        }

    async def issue_production(self, task_id, data, viewer) -> list[dict]:
        """按任务的实际订单领料。首行流水主键同时标识本批，重试不会二次扣减。"""
        from app.models.inventory import StockRecord
        from app.models.task import ProductionTask
        from app.models.business_document import BusinessDocument
        from app.models.outsource import OutsourceTask
        from app.services.order_task_assignment_service import task_visibility_clause
        from app.services.task_service import (
            OUTSOURCE_BLOCKING_STATUSES, get_task_order_item_options, task_order_review_required,
        )

        if len({line.item_id for line in data.materials}) != len(data.materials):
            raise ValueError("同一物料请合并数量")
        source = (await self.db.execute(
            select(ProductionTask, BusinessDocument)
            .join(BusinessDocument, ProductionTask.document_id == BusinessDocument.id)
            .where(ProductionTask.id == task_id, task_visibility_clause(ProductionTask, viewer),
                   BusinessDocument.doc_type == "order", BusinessDocument.deleted_at.is_(None))
            .with_for_update(of=(ProductionTask, BusinessDocument))
        )).first()
        if not source:
            raise ValueError("制作任务不可用")
        task, order = source
        if await self.db.get(StockRecord, data.request_id):
            raise ValueError("本批已出库，请查看库存流水，无需重复提交")
        if (order.status in {"pending_confirm", "cancelled", "completed"}
                or task.scope_status != "active" or task_order_review_required(task)
                or task.status not in {"pending", "in_progress", "rework"}):
            raise ValueError("请先核对订单、制作状态和变更复核结果")
        options = await get_task_order_item_options(self.db, "production", task_id, viewer)
        item = next((o for o in options if str(o["id"]) == str(data.order_item_id)), None)
        if not item or not item["is_linked"] or not item["can_select"] or item["stage"] != "in_production":
            raise ValueError("明细已变化或不在当前可执行范围内")
        blocked = await self.db.scalar(select(OutsourceTask.id).where(
            OutsourceTask.related_doc_id == order.id, OutsourceTask.related_doc_type == "order",
            OutsourceTask.task_type == "production", OutsourceTask.deleted_at.is_(None),
            OutsourceTask.status.in_(OUTSOURCE_BLOCKING_STATUSES),
            (OutsourceTask.order_item_id == data.order_item_id) | OutsourceTask.order_item_id.is_(None),
        ).limit(1))
        if blocked:
            raise ValueError("存在未完成的外协，请先核对自制范围")
        note = f'{order.doc_no} · {task.production_no} · {item["item_name"]} {data.remark}'.strip()
        records = []
        for line in sorted(data.materials, key=lambda line: line.item_id):
            records.append(await self.stock_out({
                "item_id": str(line.item_id), "quantity": line.quantity, "document_id": str(order.id),
                "operator": viewer.id, "remark": note, "record_id": data.request_id if not records else None,
            }))
        return records
