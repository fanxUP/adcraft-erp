from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.permissions import (
    require_permission, require_all_permissions,
    PERM_PRODUCTION_TASK_READ, PERM_PRODUCTION_TASK_CHANGE_STATUS,
    PERM_INVENTORY_READ,
    PERM_INVENTORY_CREATE,
    PERM_INVENTORY_UPDATE,
    PERM_INVENTORY_STOCK_IN,
    PERM_INVENTORY_STOCK_OUT,
)
from app.models.user import User
from app.schemas.common import success, success_paginated, error
from app.schemas.inventory import ProductionIssue, InventoryItemCreate, InventoryItemUpdate, StockRecordCreate
from app.services.inventory_service import InventoryService
from app.services.operation_log_service import log_operation, OBJ_INVENTORY, ACTION_STOCK_IN, ACTION_STOCK_OUT

router = APIRouter(prefix="/inventory", tags=["Inventory"])


@router.get("/items")
async def list_items(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    keyword: str | None = None,
    category: str | None = None,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission(PERM_INVENTORY_READ)),
):
    service = InventoryService(db)
    items, total = await service.list_items(page, page_size, keyword, category)
    return success_paginated(items, total, page, page_size)


@router.get("/items/{item_id}")
async def get_item(
    item_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission(PERM_INVENTORY_READ)),
):
    service = InventoryService(db)
    item = await service.get_item(UUID(item_id))
    if not item:
        return error(40401, "物料不存在")
    return success(item)


@router.post("/items")
async def create_item(
    data: InventoryItemCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission(PERM_INVENTORY_CREATE)),
):
    service = InventoryService(db)
    item = await service.create_item(data.model_dump())
    return success(item)


@router.put("/items/{item_id}")
async def update_item(
    item_id: str,
    data: InventoryItemUpdate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission(PERM_INVENTORY_UPDATE)),
):
    service = InventoryService(db)
    try:
        item = await service.update_item(UUID(item_id), data.model_dump(exclude_none=True))
        return success(item)
    except ValueError as e:
        return error(40401, str(e))


@router.get("/records")
async def list_records(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    item_id: str | None = None,
    record_type: str | None = None,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission(PERM_INVENTORY_READ)),
):
    service = InventoryService(db)
    iid = UUID(item_id) if item_id else None
    records, total = await service.list_records(page, page_size, iid, record_type)
    return success_paginated(records, total, page, page_size)


@router.post("/stock-in")
async def stock_in(
    data: StockRecordCreate,
    request: Request,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission(PERM_INVENTORY_STOCK_IN)),
):
    service = InventoryService(db)
    record = await service.stock_in(data.model_dump())
    await log_operation(db, current_user.id, current_user.real_name or current_user.username,
                        OBJ_INVENTORY, UUID(record["item_id"]), ACTION_STOCK_IN,
                        ip_address=request.client.host if request.client else None,
                        after_data={"quantity": record["quantity"], "record_type": "in"})
    return success(record)


@router.post("/stock-out")
async def stock_out(
    data: StockRecordCreate,
    request: Request,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission(PERM_INVENTORY_STOCK_OUT)),
):
    service = InventoryService(db)
    try:
        record = await service.stock_out(data.model_dump())
        await log_operation(db, current_user.id, current_user.real_name or current_user.username,
                            OBJ_INVENTORY, UUID(record["item_id"]), ACTION_STOCK_OUT,
                            ip_address=request.client.host if request.client else None,
                            after_data={"quantity": record["quantity"], "record_type": "out"})
        return success(record)
    except ValueError as e:
        return error(40001, str(e))


@router.post("/production/{task_id}/issue")
async def issue_materials(
    task_id: UUID,
    data: ProductionIssue,
    request: Request,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_all_permissions(
        PERM_INVENTORY_READ, PERM_INVENTORY_STOCK_OUT,
        PERM_PRODUCTION_TASK_READ, PERM_PRODUCTION_TASK_CHANGE_STATUS,
    )),
):
    service = InventoryService(db)
    try:
        async with db.begin_nested():
            records = await service.issue_production(task_id, data, current_user)
            for row in records:
                await log_operation(
                    db, current_user.id, current_user.real_name or current_user.username,
                    OBJ_INVENTORY, UUID(row["item_id"]), ACTION_STOCK_OUT,
                    ip_address=request.client.host if request.client else None,
                    after_data={"quantity": row["quantity"], "record_type": "out",
                                "task_id": str(task_id), "order_item_id": str(data.order_item_id),
                                "record_id": row["id"], "request_id": str(data.request_id)},
                )
        return success({"count": len(records)})
    except ValueError as exc:
        return error(40001, str(exc))
