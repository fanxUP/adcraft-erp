from uuid import UUID

from fastapi import APIRouter, Body, Depends, HTTPException, Query, Request, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.permissions import (
    PERM_OUTSOURCE_CENTER_READ,
    PERM_OUTSOURCE_PAYMENT_CREATE,
    PERM_OUTSOURCE_PAYMENT_READ,
    PERM_OUTSOURCE_TASK_CHANGE_STATUS,
    PERM_OUTSOURCE_TASK_CREATE,
    PERM_OUTSOURCE_TASK_DELETE,
    PERM_OUTSOURCE_TASK_PERMANENT_DELETE,
    PERM_OUTSOURCE_TASK_READ,
    PERM_OUTSOURCE_TASK_UPDATE,
    PERM_OUTSOURCE_VENDOR_CREATE,
    PERM_OUTSOURCE_VENDOR_DELETE,
    PERM_OUTSOURCE_VENDOR_READ,
    PERM_OUTSOURCE_VENDOR_UPDATE,
    PERM_ORDER_VIEW_PRICE,
    require_all_permissions,
    require_permission,
    user_has_permission,
)
from app.models.user import User
from app.schemas.common import success, success_paginated, error
from app.schemas.outsource import (
    VendorCreate,
    VendorUpdate,
    OutsourceTaskCreate,
    OutsourceTaskUpdate,
    OutsourceOrderItemSend,
    OutsourcePaymentCreate,
)
from app.services.company_account_service import require_account_selection
from app.services.outsource_service import OutsourceService
from app.services.operation_log_service import log_operation, ACTION_CREATE, ACTION_UPDATE, ACTION_DELETE, ACTION_STATUS_CHANGE
from app.services.operation_log_service import OBJ_OUTSOURCE_VENDOR, OBJ_OUTSOURCE_TASK, OBJ_OUTSOURCE_PAYMENT

router = APIRouter(prefix="/outsource", tags=["Outsource"], dependencies=[Depends(require_account_selection)])


def _ensure_outsource_task_status_permission(current_user: User, payload: dict) -> None:
    """Keep status mutation separate from ordinary task edits."""

    if "status" in payload and not user_has_permission(
        current_user,
        PERM_OUTSOURCE_TASK_CHANGE_STATUS,
    ):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="权限不足：当前账号没有变更外协任务状态的权限",
        )


# ── Vendor ──

@router.get("/vendors")
async def list_vendors(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    keyword: str | None = None,
    service_type: str | None = None,
    is_active: bool | None = True,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_all_permissions(PERM_OUTSOURCE_CENTER_READ, PERM_OUTSOURCE_VENDOR_READ)),
):
    service = OutsourceService(db, viewer=current_user)
    vendors, total = await service.list_vendors(page, page_size, keyword, service_type, is_active)
    return success_paginated(vendors, total, page, page_size)


@router.get("/vendors/{vendor_id}")
async def get_vendor(
    vendor_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_all_permissions(PERM_OUTSOURCE_CENTER_READ, PERM_OUTSOURCE_VENDOR_READ)),
):
    service = OutsourceService(db, viewer=current_user)
    vendor = await service.get_vendor(UUID(vendor_id))
    if not vendor:
        return error(40401, "外协商不存在")
    return success(vendor)


@router.post("/vendors")
async def create_vendor(
    data: VendorCreate,
    request: Request,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_all_permissions(PERM_OUTSOURCE_CENTER_READ, PERM_OUTSOURCE_VENDOR_CREATE)),
):
    service = OutsourceService(db, viewer=current_user)
    try:
        vendor = await service.create_vendor(data.model_dump(exclude_unset=True))
    except ValueError as exc:
        return error(40001, str(exc))
    await log_operation(db, current_user.id, current_user.real_name or current_user.username,
                        OBJ_OUTSOURCE_VENDOR, UUID(vendor["id"]), ACTION_CREATE,
                        ip_address=request.client.host if request.client else None,
                        after_data={"name": vendor["name"], "vendor_no": vendor["vendor_no"]})
    return success(vendor)


@router.put("/vendors/{vendor_id}")
async def update_vendor(
    vendor_id: str,
    data: VendorUpdate,
    request: Request,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_all_permissions(PERM_OUTSOURCE_CENTER_READ, PERM_OUTSOURCE_VENDOR_UPDATE)),
):
    service = OutsourceService(db, viewer=current_user)
    vid = UUID(vendor_id)
    try:
        vendor = await service.update_vendor(vid, data.model_dump(exclude_none=True))
        await log_operation(db, current_user.id, current_user.real_name or current_user.username,
                            OBJ_OUTSOURCE_VENDOR, vid, ACTION_UPDATE,
                            ip_address=request.client.host if request.client else None)
        return success(vendor)
    except ValueError as e:
        return error(40401, str(e))


@router.delete("/vendors/{vendor_id}")
async def delete_vendor(
    vendor_id: str,
    request: Request,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_all_permissions(PERM_OUTSOURCE_CENTER_READ, PERM_OUTSOURCE_VENDOR_DELETE)),
):
    service = OutsourceService(db, viewer=current_user)
    vid = UUID(vendor_id)
    try:
        ok = await service.delete_vendor(vid)
    except ValueError as exc:
        return error(40001, str(exc))
    if not ok:
        return error(40401, "外协商不存在")
    await log_operation(db, current_user.id, current_user.real_name or current_user.username,
                        OBJ_OUTSOURCE_VENDOR, vid, ACTION_DELETE,
                        ip_address=request.client.host if request.client else None)
    return success(None)


# ── Task ──

@router.get("/task-groups")
async def list_task_groups(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    status: str | None = None,
    vendor_id: UUID | None = None,
    order_id: UUID | None = None,
    task_type: str | None = None,
    source_task_type: str | None = None,
    source_task_id: UUID | None = None,
    order_item_id: UUID | None = None,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_all_permissions(PERM_OUTSOURCE_CENTER_READ, PERM_OUTSOURCE_TASK_READ)),
):
    """按来源内部任务业务编号返回外协任务折叠组。"""
    service = OutsourceService(db, viewer=current_user)
    groups, total = await service.list_task_groups(
        page,
        page_size,
        status,
        vendor_id,
        order_id,
        source_task_type,
        source_task_id,
        task_type,
        order_item_id,
    )
    return success_paginated(groups, total, page, page_size)


@router.get("/task-groups/{group_key}/tasks")
async def list_task_group_tasks(
    group_key: str,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    status: str | None = None,
    vendor_id: UUID | None = None,
    order_id: UUID | None = None,
    task_type: str | None = None,
    source_task_type: str | None = None,
    source_task_id: UUID | None = None,
    order_item_id: UUID | None = None,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_all_permissions(PERM_OUTSOURCE_CENTER_READ, PERM_OUTSOURCE_TASK_READ)),
):
    """按折叠组分页返回外协任务明细，写操作仍复用现有任务接口。"""
    service = OutsourceService(db, viewer=current_user)
    try:
        tasks, total = await service.list_task_group_tasks(
            group_key,
            page,
            page_size,
            status,
            vendor_id,
            order_id,
            source_task_type,
            source_task_id,
            task_type,
            order_item_id,
        )
        return success_paginated(tasks, total, page, page_size)
    except ValueError as e:
        return error(40001, str(e))

@router.get("/tasks")
async def list_tasks(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    status: str | None = None,
    vendor_id: str | None = None,
    order_id: str | None = None,
    task_type: str | None = None,
    source_task_type: str | None = None,
    source_task_id: str | None = None,
    order_item_id: str | None = None,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_all_permissions(PERM_OUTSOURCE_CENTER_READ, PERM_OUTSOURCE_TASK_READ)),
):
    service = OutsourceService(db, viewer=current_user)
    vid = UUID(vendor_id) if vendor_id else None
    oid = UUID(order_id) if order_id else None
    stid = UUID(source_task_id) if source_task_id else None
    oiid = UUID(order_item_id) if order_item_id else None
    tasks, total = await service.list_tasks(
        page,
        page_size,
        status,
        vid,
        oid,
        source_task_type,
        stid,
        task_type,
        oiid,
    )
    return success_paginated(tasks, total, page, page_size)


@router.get("/orders/{order_id}/items-summary")
async def get_order_item_summary(
    order_id: str,
    task_type: str | None = None,
    source_task_type: str | None = None,
    source_task_id: str | None = None,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_all_permissions(PERM_OUTSOURCE_CENTER_READ, PERM_OUTSOURCE_TASK_READ)),
):
    """返回当前订单明细的外协分配与成本摘要。"""
    service = OutsourceService(db, viewer=current_user)
    try:
        return success(
            await service.get_order_item_summary(
                UUID(order_id),
                task_type=task_type,
                source_task_type=source_task_type,
                source_task_id=UUID(source_task_id) if source_task_id else None,
            )
        )
    except ValueError as e:
        return error(40001, str(e))


@router.post("/orders/{order_id}/items/{item_id}/send")
async def send_order_item(
    order_id: str,
    item_id: str,
    data: OutsourceOrderItemSend,
    request: Request,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_all_permissions(PERM_OUTSOURCE_CENTER_READ, PERM_OUTSOURCE_TASK_CREATE)),
):
    """从当前内部任务把一个订单明细发送为外协任务。"""
    service = OutsourceService(db, viewer=current_user)
    order_uuid = UUID(order_id)
    item_uuid = UUID(item_id)
    try:
        task = await service.send_order_item(
            order_uuid,
            item_uuid,
            data.model_dump(),
        )
        await log_operation(
            db,
            current_user.id,
            current_user.real_name or current_user.username,
            OBJ_OUTSOURCE_TASK,
            UUID(task["id"]),
            ACTION_CREATE,
            ip_address=request.client.host if request.client else None,
            after_data={
                "task_no": task["task_no"],
                "order_id": str(order_uuid),
                "order_item_id": str(item_uuid),
                "quantity": task.get("quantity"),
            },
        )
        return success(task)
    except ValueError as e:
        return error(40001, str(e))


@router.get("/tasks/payment-summary/{task_id}")
async def get_task_payment_summary(
    task_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission(PERM_OUTSOURCE_PAYMENT_READ)),
):
    """获取外协任务付款摘要：总金额、已付、未付、付款明细"""
    from uuid import UUID
    service = OutsourceService(db, viewer=current_user)
    summary = await service.get_task_payment_summary(UUID(task_id))
    if not summary:
        return error(40401, "外协任务不存在")
    return success(summary)


@router.get("/tasks/{task_id}")
async def get_task(
    task_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_all_permissions(PERM_OUTSOURCE_CENTER_READ, PERM_OUTSOURCE_TASK_READ)),
):
    service = OutsourceService(db, viewer=current_user)
    task = await service.get_task(UUID(task_id))
    if not task:
        return error(40401, "外协任务不存在")
    return success(task)


@router.post("/tasks")
async def create_task(
    data: OutsourceTaskCreate,
    request: Request,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_all_permissions(PERM_OUTSOURCE_CENTER_READ, PERM_OUTSOURCE_TASK_CREATE)),
):
    service = OutsourceService(db, viewer=current_user)
    task = await service.create_task(data.model_dump())
    await log_operation(db, current_user.id, current_user.real_name or current_user.username,
                        OBJ_OUTSOURCE_TASK, UUID(task["id"]), ACTION_CREATE,
                        ip_address=request.client.host if request.client else None,
                        after_data={"task_no": task["task_no"], "vendor_id": task.get("vendor_id")})
    return success(task)


@router.put("/tasks/{task_id}")
async def update_task(
    task_id: str,
    data: OutsourceTaskUpdate,
    request: Request,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_all_permissions(PERM_OUTSOURCE_CENTER_READ, PERM_OUTSOURCE_TASK_UPDATE)),
):
    payload = data.model_dump(exclude_unset=True)
    _ensure_outsource_task_status_permission(current_user, payload)
    service = OutsourceService(db, viewer=current_user)
    tid = UUID(task_id)
    try:
        task = await service.update_task(tid, payload)
        await log_operation(db, current_user.id, current_user.real_name or current_user.username,
                            OBJ_OUTSOURCE_TASK, tid, ACTION_UPDATE,
                            ip_address=request.client.host if request.client else None,
                            after_data={"status": task.get("status")})
        return success(task)
    except ValueError as e:
        return error(40401, str(e))


# ── Payment ──

@router.get("/payments")
async def list_payments(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    vendor_id: str | None = None,
    task_id: str | None = None,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission(PERM_OUTSOURCE_PAYMENT_READ)),
):
    service = OutsourceService(db, viewer=current_user)
    vid = UUID(vendor_id) if vendor_id else None
    tid = UUID(task_id) if task_id else None
    payments, total = await service.list_payments(page, page_size, vid, tid)
    return success_paginated(payments, total, page, page_size)


@router.post("/payments")
async def create_payment(
    data: OutsourcePaymentCreate,
    request: Request,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission(PERM_OUTSOURCE_PAYMENT_CREATE)),
):
    service = OutsourceService(db, viewer=current_user)
    payment = await service.create_payment(
        data.model_dump(),
        created_by=current_user.id,
    )
    await log_operation(db, current_user.id, current_user.real_name or current_user.username,
                        OBJ_OUTSOURCE_PAYMENT, UUID(payment["id"]), ACTION_CREATE,
                        ip_address=request.client.host if request.client else None,
                        after_data={"payment_no": payment["payment_no"], "amount": payment["amount"]})
    return success(payment)


# ── Cancel Task ──
@router.post("/tasks/{task_id}/cancel")
async def cancel_task(
    task_id: str,
    request: Request,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_all_permissions(PERM_OUTSOURCE_CENTER_READ, PERM_OUTSOURCE_TASK_CHANGE_STATUS)),
):
    """取消外协任务，需要外协任务状态权限。"""
    service = OutsourceService(db, viewer=current_user)
    tid = UUID(task_id)
    try:
        task = await service.cancel_task(tid)
        await log_operation(db, current_user.id, current_user.real_name or current_user.username,
                            OBJ_OUTSOURCE_TASK, tid, ACTION_STATUS_CHANGE,
                            ip_address=request.client.host if request.client else None,
                            after_data={"status": "cancelled"})
        return success(task)
    except ValueError as e:
        return error(40401, str(e))


# ── Revert Task (completed → in_progress) ──

@router.post("/tasks/{task_id}/revert")
async def revert_task(
    task_id: str,
    request: Request,
    reason: str | None = Body(None, embed=True, max_length=500),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_all_permissions(PERM_OUTSOURCE_CENTER_READ, PERM_OUTSOURCE_TASK_CHANGE_STATUS)),
):
    """退回已完成的外协任务为进行中，需要外协任务状态权限。"""
    service = OutsourceService(db, viewer=current_user)
    tid = UUID(task_id)
    try:
        task = await service.revert_task(tid)
        await log_operation(db, current_user.id, current_user.real_name or current_user.username,
                            OBJ_OUTSOURCE_TASK, tid, ACTION_STATUS_CHANGE,
                            ip_address=request.client.host if request.client else None,
                            after_data={"status": "in_progress", "reason": (reason or "").strip()})
        return success(task)
    except ValueError as e:
        return error(40401, str(e))


# ── Delete Task (cancelled only) ──

@router.delete("/tasks/{task_id}")
async def delete_task(
    task_id: str,
    request: Request,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_all_permissions(PERM_OUTSOURCE_CENTER_READ, PERM_OUTSOURCE_TASK_DELETE)),
):
    """软删除外协任务并保留关联付款事实，需要外协任务删除权限。"""
    service = OutsourceService(db, viewer=current_user)
    tid = UUID(task_id)
    try:
        result = await service.delete_task(tid)
        await log_operation(db, current_user.id, current_user.real_name or current_user.username,
                            OBJ_OUTSOURCE_TASK, tid, ACTION_DELETE,
                            ip_address=request.client.host if request.client else None,
                            after_data={"preserved_payment_count": result["preserved_payment_count"]})
        return success(result)
    except ValueError as e:
        return error(40401, str(e))


# ── Recycle Bin ──

@router.get("/tasks/recycle/list")
async def list_deleted_tasks(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_all_permissions(PERM_OUTSOURCE_CENTER_READ, PERM_OUTSOURCE_TASK_DELETE)),
):
    """列出已删除的外协任务（回收站）"""
    service = OutsourceService(db, viewer=current_user)
    tasks, total = await service.list_deleted(page, page_size)
    return success_paginated(tasks, total, page, page_size)


@router.post("/tasks/{task_id}/restore")
async def restore_task(
    task_id: str,
    request: Request,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_all_permissions(PERM_OUTSOURCE_CENTER_READ, PERM_OUTSOURCE_TASK_DELETE)),
):
    """从回收站恢复外协任务"""
    service = OutsourceService(db, viewer=current_user)
    tid = UUID(task_id)
    try:
        task = await service.restore_task(tid)
        await log_operation(db, current_user.id, current_user.real_name or current_user.username,
                            OBJ_OUTSOURCE_TASK, tid, "restore",
                            ip_address=request.client.host if request.client else None,
                            after_data={"status": task["status"]})
        return success(task)
    except ValueError as e:
        return error(40401, str(e))


@router.delete("/tasks/recycle/{task_id}")
async def permanently_delete_task(
    task_id: UUID,
    request: Request,
    reason: str = Body(..., embed=True, min_length=5, max_length=500),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_all_permissions(
        PERM_OUTSOURCE_CENTER_READ,
        PERM_OUTSOURCE_TASK_DELETE,
        PERM_OUTSOURCE_TASK_PERMANENT_DELETE,
    )),
):
    """Hard-delete one eligible recycle task and atomically record its tombstone."""
    service = OutsourceService(db, viewer=current_user)
    try:
        result = await service.permanently_delete_task(
            task_id,
            reason=reason,
        )
        await log_operation(
            db,
            current_user.id,
            current_user.real_name or current_user.username,
            OBJ_OUTSOURCE_TASK,
            task_id,
            "permanent_delete",
            ip_address=request.client.host if request.client else None,
            before_data=result["snapshot"],
            after_data={
                "task_no": result["task_no"],
                "reason": result["reason"],
                "deleted": True,
            },
        )
        return success({"task_id": result["task_id"], "task_no": result["task_no"]})
    except ValueError as e:
        return error(40001, str(e))


# ── Quote & Order dropdown data ──

@router.get("/quotes-for-dropdown")
async def list_quotes_for_dropdown(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_all_permissions(PERM_OUTSOURCE_CENTER_READ, PERM_OUTSOURCE_TASK_READ)),
):
    """返回所有报价单供下拉选择（精简字段）"""
    from sqlalchemy import select
    from app.models.business_document import BusinessDocument
    result = await db.execute(
        select(BusinessDocument.id, BusinessDocument.doc_no, BusinessDocument.project_name,
               BusinessDocument.customer_name, BusinessDocument.department, BusinessDocument.total_amount)
        .where(BusinessDocument.deleted_at.is_(None), BusinessDocument.doc_type == "quote",
               BusinessDocument.status != "converted")
        .order_by(BusinessDocument.created_at.desc())
    )
    rows = result.all()
    can_view_order_price = user_has_permission(current_user, PERM_ORDER_VIEW_PRICE)
    return success([
        {"id": str(r.id), "label": f"{r.doc_no} — {(r.department or '-')} — {r.project_name}"
         + (f" — ¥{(float(r.total_amount) if r.total_amount else 0):.2f}" if can_view_order_price else ""),
         "quote_no": r.doc_no, "project_name": r.project_name, "customer_name": r.customer_name}
        for r in rows
    ])


@router.get("/orders-for-dropdown")
async def list_orders_for_dropdown(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_all_permissions(PERM_OUTSOURCE_CENTER_READ, PERM_OUTSOURCE_TASK_READ)),
):
    """返回所有订单供下拉选择（精简字段）"""
    from sqlalchemy import select
    from app.models.business_document import BusinessDocument
    result = await db.execute(
        select(BusinessDocument.id, BusinessDocument.doc_no, BusinessDocument.project_name,
               BusinessDocument.department, BusinessDocument.total_amount)
        .where(BusinessDocument.deleted_at.is_(None), BusinessDocument.doc_type == "order")
        .order_by(BusinessDocument.created_at.desc())
    )
    rows = result.all()
    can_view_order_price = user_has_permission(current_user, PERM_ORDER_VIEW_PRICE)
    return success([
        {"id": str(r.id), "label": f"{r.doc_no} — {(r.department or '-')} — {r.project_name}"
         + (f" — ¥{(float(r.total_amount) if r.total_amount else 0):.2f}" if can_view_order_price else ""),
         "order_no": r.doc_no, "project_name": r.project_name}
        for r in rows
    ])


@router.get("/orders/{order_id}/items-for-dropdown")
async def list_order_items_for_dropdown(
    order_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_all_permissions(PERM_OUTSOURCE_CENTER_READ, PERM_OUTSOURCE_TASK_READ)),
):
    """返回一个有效订单的有效明细供手工外协表单选择。"""
    service = OutsourceService(db, viewer=current_user)
    try:
        return success(await service.list_order_items_for_dropdown(UUID(order_id)))
    except ValueError as e:
        return error(40001, str(e))
