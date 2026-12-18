"""高空作业车台账模块 — API 路由"""
import json
import uuid as _uuid
from datetime import date
from typing import Optional
from uuid import UUID
from urllib.parse import quote

from fastapi import APIRouter, Body, Depends, File, Form, HTTPException, Query, Request, UploadFile
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.database import get_db
from app.core.deps import get_current_user
from app.core.permissions import (
    require_permission,
    require_all_permissions,
    PERM_AERIAL_READ,
    PERM_AERIAL_CREATE,
    PERM_AERIAL_UPDATE,
    PERM_AERIAL_DELETE,
    PERM_AERIAL_FINANCE,
    PERM_AERIAL_WAGE,
)
from app.models.user import User
from app.schemas.aerial import (
    AerialAgentMessageIngest, AerialAgentDraftConfirm, AerialAgentDraftReject,
    AerialReceiptPreviewInput, AerialReceiptMatchInput, AerialReceiptReverseInput,
    AerialReceiptNewPreviewInput, AerialReceiptRegisterInput,
    AerialReceiptRefundPreviewInput, AerialReceiptRefundInput,
)
from app.schemas.common import success, success_paginated
from app.services.aerial_service import AerialService
from app.services.aerial_receipt_service import AerialReceiptService
from app.services.operation_log_service import log_operation


# ── Routers ─────────────────────────────────────────────────────────────────

router = APIRouter(prefix="/aerial/vehicles", tags=["Aerial Vehicles"])
personnel_router = APIRouter(prefix="/aerial/personnel", tags=["Aerial Personnel"])
profit_router = APIRouter(prefix="/aerial/profit-checks", tags=["Aerial Profit"])
ledger_router = APIRouter(prefix="/aerial/ledgers", tags=["Aerial Ledgers"])
expense_router = APIRouter(prefix="/aerial/personnel-expenses", tags=["Aerial Personnel Expenses"])
wage_router = APIRouter(prefix="/aerial/personnel-wages", tags=["Aerial Personnel Wages"])
cost_router = APIRouter(prefix="/aerial/vehicle-costs", tags=["Aerial Vehicle Costs"])
safety_router = APIRouter(prefix="/aerial/safety-checks", tags=["Aerial Safety Checks"])
attachment_router = APIRouter(prefix="/aerial/attachments", tags=["Aerial Attachments"])
dashboard_router = APIRouter(prefix="/aerial/dashboard", tags=["Aerial Dashboard"])
report_router = APIRouter(prefix="/aerial/reports", tags=["Aerial Reports"])
attendance_router = APIRouter(prefix="/aerial/attendance", tags=["Aerial Attendance"])
receipt_router = APIRouter(prefix="/aerial/receipt-matches", tags=["Aerial Receipt Matches"])


def _svc(db, user, request) -> AerialService:
    ip = request.client.host if request.client else ""
    return AerialService(db, user, ip)


@receipt_router.get("/sources")
async def list_aerial_receipt_sources(
    keyword: str | None = Query(None, max_length=120),
    date_from: date | None = Query(None),
    date_to: date | None = Query(None),
    entry_id: _uuid.UUID | None = Query(None),
    limit: int = Query(100, ge=1, le=200),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_all_permissions(PERM_AERIAL_READ, "company_account:ledger_read")),
):
    try:
        return success(await AerialReceiptService(db, current_user).list_sources(
            keyword=keyword, date_from=date_from, date_to=date_to, entry_id=entry_id, limit=limit,
        ))
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@receipt_router.post("/preview")
async def preview_aerial_receipt_match(
    data: AerialReceiptPreviewInput,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_all_permissions(PERM_AERIAL_READ, "company_account:ledger_read")),
):
    try:
        allocations = [item.model_dump() for item in data.allocations]
        return success(await AerialReceiptService(db, current_user).preview(data.bank_entry_id, allocations))
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@receipt_router.post("/new/preview")
async def preview_new_aerial_receipt(
    data: AerialReceiptNewPreviewInput,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_all_permissions(PERM_AERIAL_READ, "company_account:ledger_create")),
):
    try:
        return success(await AerialReceiptService(db, current_user).preview_new_receipt(
            data.account_id, data.entry_date, data.amount,
            [item.model_dump() for item in data.allocations],
        ))
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@receipt_router.post("/new")
async def register_new_aerial_receipt(
    data: AerialReceiptRegisterInput,
    request: Request,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_all_permissions(PERM_AERIAL_FINANCE, "company_account:ledger_create")),
):
    try:
        result = await AerialReceiptService(db, current_user).create_new_receipt(
            account_id=data.account_id,
            entry_date=data.entry_date,
            amount=data.amount,
            allocations=[item.model_dump() for item in data.allocations],
            request_id=data.request_id,
            version=data.version,
            reason=data.reason,
            counterparty_name=data.counterparty_name,
            summary=data.summary,
        )
        if not result.get("idempotent"):
            await log_operation(
                db,
                current_user.id,
                current_user.real_name or current_user.username,
                "aerial_receipt",
                UUID(result["bank_entry_id"]),
                "create_and_match",
                ip_address=request.client.host if request.client else None,
                after_data={
                    "bank_entry_id": result["bank_entry_id"],
                    "amount": str(data.amount),
                    "ledger_ids": [str(item.ledger_id) for item in data.allocations],
                    "reason": data.reason,
                },
            )
        return success(result)
    except ValueError as exc:
        await db.rollback()
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@receipt_router.post("")
async def match_aerial_receipt(
    data: AerialReceiptMatchInput,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_all_permissions(PERM_AERIAL_FINANCE, "company_account:ledger_read")),
):
    try:
        result = await AerialReceiptService(db, current_user).match(
            data.bank_entry_id,
            [item.model_dump() for item in data.allocations],
            request_id=data.request_id,
            version=data.version,
            reason=data.reason,
        )
        return success(result)
    except ValueError as exc:
        await db.rollback()
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@receipt_router.post("/{match_id}/refund-preview")
async def preview_aerial_receipt_refund(
    match_id: _uuid.UUID,
    data: AerialReceiptRefundPreviewInput,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_all_permissions(PERM_AERIAL_READ, "company_account:ledger_create")),
):
    try:
        return success(await AerialReceiptService(db, current_user).preview_refund(
            match_id, data.account_id, data.entry_date, data.amount,
        ))
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@receipt_router.post("/{match_id}/refund")
async def register_aerial_receipt_refund(
    match_id: _uuid.UUID,
    data: AerialReceiptRefundInput,
    request: Request,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_all_permissions(PERM_AERIAL_FINANCE, "company_account:ledger_create")),
):
    try:
        result = await AerialReceiptService(db, current_user).register_refund(
            match_id,
            account_id=data.account_id,
            entry_date=data.entry_date,
            amount=data.amount,
            request_id=data.request_id,
            version=data.version,
            reason=data.reason,
            counterparty_name=data.counterparty_name,
            summary=data.summary,
        )
        if not result.get("idempotent"):
            await log_operation(
                db,
                current_user.id,
                current_user.real_name or current_user.username,
                "aerial_receipt_refund",
                UUID(result["refund_entry_id"]),
                "register",
                ip_address=request.client.host if request.client else None,
                after_data={
                    "refund_entry_id": result["refund_entry_id"],
                    "match_id": str(match_id),
                    "amount": str(data.amount),
                    "reason": data.reason,
                },
            )
        return success(result)
    except ValueError as exc:
        await db.rollback()
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@receipt_router.post("/{match_id}/reverse")
async def reverse_aerial_receipt_match(
    match_id: _uuid.UUID,
    data: AerialReceiptReverseInput,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_all_permissions(PERM_AERIAL_FINANCE, "company_account:ledger_read")),
):
    try:
        return success(await AerialReceiptService(db, current_user).reverse(match_id, reason=data.reason))
    except ValueError as exc:
        await db.rollback()
        raise HTTPException(status_code=422, detail=str(exc)) from exc


# ── 高空车档案 ──────────────────────────────────────────────────────────────

@router.get("")
async def list_vehicles(
    keyword: str = Query("", description="搜索关键字"),
    status: str = Query("", description="状态筛选"),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission(PERM_AERIAL_READ)),
    request: Request = None,
):
    svc = _svc(db, current_user, request)
    items, total = await svc.list_vehicles(keyword, status, page, page_size)
    return success_paginated(items, total, page, page_size)


@router.post("")
async def create_vehicle(
    data: dict,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission(PERM_AERIAL_CREATE)),
    request: Request = None,
):
    svc = _svc(db, current_user, request)
    result = await svc.create_vehicle(data)
    return success(result)


@router.get("/expiring")
async def list_expiring_vehicles(
    days: int = Query(30, ge=1, le=365, description="提前提醒天数"),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission(PERM_AERIAL_READ)),
    request: Request = None,
):
    """保险/年检在 N 天内到期或已过期的车辆（含 days_left/urgency）。"""
    svc = _svc(db, current_user, request)
    items = await svc.list_vehicles_expiring(days)
    return success(items)


@router.post("/expiry-notifications/check")
async def check_expiry_notifications(
    days: int = Query(30, ge=1, le=365, description="提前提醒天数"),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission(PERM_AERIAL_READ)),
    request: Request = None,
):
    """为当前用户创建保险/年检到期提醒通知（未读同 key 去重）。"""
    svc = _svc(db, current_user, request)
    result = await svc.check_expiry_notifications(days, user_id=current_user.id)
    return success(result)


@router.get("/{vehicle_id}")
async def get_vehicle(
    vehicle_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission(PERM_AERIAL_READ)),
    request: Request = None,
):
    svc = _svc(db, current_user, request)
    result = await svc.get_vehicle(vehicle_id)
    return success(result)


@router.patch("/{vehicle_id}")
async def update_vehicle(
    vehicle_id: str,
    data: dict,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission(PERM_AERIAL_UPDATE)),
    request: Request = None,
):
    svc = _svc(db, current_user, request)
    result = await svc.update_vehicle(vehicle_id, data)
    return success(result)


@router.delete("/{vehicle_id}")
async def delete_vehicle(
    vehicle_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission(PERM_AERIAL_DELETE)),
    request: Request = None,
):
    svc = _svc(db, current_user, request)
    try:
        result = await svc.delete_vehicle(vehicle_id)
        return success(result)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))


@router.get("/{vehicle_id}/attachments")
async def list_vehicle_attachments(
    vehicle_id: str,
    attachment_type: str = Query("", description="附件类型过滤"),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission(PERM_AERIAL_READ)),
    request: Request = None,
):
    svc = _svc(db, current_user, request)
    items = await svc.list_vehicle_attachments(vehicle_id, attachment_type or None)
    return success(items)


@router.post("/{vehicle_id}/attachments")
async def create_vehicle_attachment(
    vehicle_id: str,
    file: UploadFile = File(...),
    attachment_type: str = Form("other"),
    remark: str = Form(""),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission(PERM_AERIAL_CREATE)),
    request: Request = None,
):
    svc = _svc(db, current_user, request)
    try:
        result = await svc.create_vehicle_attachment(vehicle_id, file, attachment_type, remark)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    return success(result)


@router.delete("/attachments/{attachment_id}")
async def delete_vehicle_attachment(
    attachment_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission(PERM_AERIAL_DELETE)),
    request: Request = None,
):
    svc = _svc(db, current_user, request)
    try:
        result = await svc.delete_vehicle_attachment(attachment_id)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    return success(result)


# ── 人员 ──────────────────────────────────────────────────────────────────

@personnel_router.get("")
async def list_personnel(
    keyword: str = Query(""),
    status: str = Query(""),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission(PERM_AERIAL_READ)),
    request: Request = None,
):
    svc = _svc(db, current_user, request)
    items, total = await svc.list_personnel(keyword, status, page, page_size)
    return success_paginated(items, total, page, page_size)


@personnel_router.post("")
async def create_personnel(
    data: dict,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission(PERM_AERIAL_CREATE)),
    request: Request = None,
):
    svc = _svc(db, current_user, request)
    result = await svc.create_personnel(data)
    return success(result)


@personnel_router.get("/{personnel_id}")
async def get_personnel(
    personnel_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission(PERM_AERIAL_READ)),
    request: Request = None,
):
    svc = _svc(db, current_user, request)
    result = await svc.get_personnel(personnel_id)
    return success(result)


@personnel_router.patch("/{personnel_id}")
async def update_personnel(
    personnel_id: str,
    data: dict,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission(PERM_AERIAL_UPDATE)),
    request: Request = None,
):
    svc = _svc(db, current_user, request)
    result = await svc.update_personnel(personnel_id, data)
    return success(result)


@personnel_router.delete("/{personnel_id}")
async def delete_personnel(
    personnel_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission(PERM_AERIAL_DELETE)),
    request: Request = None,
):
    svc = _svc(db, current_user, request)
    try:
        result = await svc.delete_personnel(personnel_id)
        return success(result)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))


@personnel_router.post("/upload")
async def upload_personnel_image(
    file: UploadFile = File(...),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission(PERM_AERIAL_CREATE)),
    request: Request = None,
):
    """上传人员图片（身份证正反面等），返回 /uploads/ 相对 URL"""
    svc = _svc(db, current_user, request)
    result = await svc.save_upload_file(file)
    return success(result)


@personnel_router.get("/{personnel_id}/attachments")
async def list_personnel_attachments(
    personnel_id: str,
    attachment_type: str = Query("", description="附件类型过滤"),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission(PERM_AERIAL_READ)),
    request: Request = None,
):
    svc = _svc(db, current_user, request)
    items = await svc.list_personnel_attachments(personnel_id, attachment_type or None)
    return success(items)


@personnel_router.post("/{personnel_id}/attachments")
async def create_personnel_attachment(
    personnel_id: str,
    file: UploadFile = File(...),
    attachment_type: str = Form("other"),
    remark: str = Form(""),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission(PERM_AERIAL_CREATE)),
    request: Request = None,
):
    svc = _svc(db, current_user, request)
    try:
        result = await svc.create_personnel_attachment(personnel_id, file, attachment_type, remark)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    return success(result)


@personnel_router.delete("/attachments/{attachment_id}")
async def delete_personnel_attachment(
    attachment_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission(PERM_AERIAL_DELETE)),
    request: Request = None,
):
    svc = _svc(db, current_user, request)
    try:
        result = await svc.delete_personnel_attachment(attachment_id)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    return success(result)


# ── 每日台账 ────────────────────────────────────────────────────────────────

@ledger_router.get("")
async def list_ledgers(
    aerial_vehicle_id: str = Query(""),
    date_from: str = Query("", description="开始日期"),
    date_to: str = Query("", description="结束日期"),
    personnel_id: str = Query(""),
    customer_name: str = Query(""),
    work_location: str = Query(""),
    payment_status: str = Query(""),
    sort_by: str = Query("", description="排序字段: ledger_no/work_date/receivable_amount/received_amount/unpaid_amount/name/customer_name/contact_phone 等"),
    sort_order: str = Query("desc", description="排序方向: asc/desc"),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission(PERM_AERIAL_READ)),
    request: Request = None,
):
    svc = _svc(db, current_user, request)
    items, total = await svc.list_ledgers(
        page=page, page_size=page_size,
        date_from=date_from, date_to=date_to, personnel_id=personnel_id,
        aerial_vehicle_id=aerial_vehicle_id, customer_name=customer_name, work_location=work_location,
        payment_status=payment_status,
        sort_by=sort_by, sort_order=sort_order,
    )
    summary = await svc.get_ledger_totals(
        date_from=date_from, date_to=date_to, personnel_id=personnel_id,
        aerial_vehicle_id=aerial_vehicle_id, customer_name=customer_name, work_location=work_location,
        payment_status=payment_status,
    )
    return success({"items": items, "total": total, "page": page, "page_size": page_size, "summary": summary})


# 注意：/locations 必须注册在 /{ledger_id} 之前，否则会被 {ledger_id}:str 通配吞掉
@ledger_router.get("/locations")
async def list_ledger_locations(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission(PERM_AERIAL_READ)),
    request: Request = None,
):
    svc = _svc(db, current_user, request)
    return success(await svc.list_work_locations())


@ledger_router.post("")
async def create_ledger(
    data: dict,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission(PERM_AERIAL_CREATE)),
    request: Request = None,
):
    svc = _svc(db, current_user, request)
    result = await svc.create_ledger(data)
    return success(result)


@ledger_router.get("/{ledger_id}")
async def get_ledger(
    ledger_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission(PERM_AERIAL_READ)),
    request: Request = None,
):
    svc = _svc(db, current_user, request)
    result = await svc.get_ledger(ledger_id)
    return success(result)


@ledger_router.patch("/{ledger_id}")
async def update_ledger(
    ledger_id: str,
    data: dict,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission(PERM_AERIAL_UPDATE)),
    request: Request = None,
):
    svc = _svc(db, current_user, request)
    result = await svc.update_ledger(ledger_id, data)
    return success(result)


@ledger_router.post("/{ledger_id}/settle")
async def settle_ledger(
    ledger_id: str,
    data: dict,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission(PERM_AERIAL_FINANCE)),
    request: Request = None,
):
    svc = _svc(db, current_user, request)
    try:
        result = await svc.settle_ledger(ledger_id, data)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return success(result)


@ledger_router.get("/{ledger_id}/settlements")
async def list_settlements(
    ledger_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission(PERM_AERIAL_READ)),
    request: Request = None,
):
    svc = _svc(db, current_user, request)
    return success(await svc.list_settlements(ledger_id))


@ledger_router.delete("/{ledger_id}/settlements/{settlement_id}")
async def delete_settlement(
    ledger_id: str,
    settlement_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission(PERM_AERIAL_FINANCE)),
    request: Request = None,
):
    svc = _svc(db, current_user, request)
    try:
        result = await svc.delete_settlement(ledger_id, settlement_id)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return success(result)


@ledger_router.delete("/{ledger_id}")
async def delete_ledger(
    ledger_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission(PERM_AERIAL_DELETE)),
    request: Request = None,
):
    svc = _svc(db, current_user, request)
    try:
        result = await svc.delete_ledger(ledger_id)
        return success(result)
    except ValueError as e:
        raise HTTPException(status_code=404 if "不存在" in str(e) else 409, detail=str(e))


# ── 人员垫付 ──────────────────────────────────────────────────────────────

@expense_router.get("")
async def list_expenses(
    date_from: str = Query(""),
    date_to: str = Query(""),
    personnel_id: str = Query(""),
    expense_type: str = Query(""),
    reimbursement_status: str = Query(""),
    ledger_id: str = Query(""),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission(PERM_AERIAL_READ)),
    request: Request = None,
):
    svc = _svc(db, current_user, request)
    items, total = await svc.list_expenses(
        page=page, page_size=page_size,
        date_from=date_from, date_to=date_to, personnel_id=personnel_id,
        expense_type=expense_type,
        reimbursement_status=reimbursement_status, ledger_id=ledger_id,
    )
    return success_paginated(items, total, page, page_size)


@expense_router.post("")
async def create_expense(
    data: dict,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission(PERM_AERIAL_CREATE)),
    request: Request = None,
):
    svc = _svc(db, current_user, request)
    result = await svc.create_expense(data)
    return success(result)


@expense_router.post("/{expense_id}/reimburse")
async def reimburse_expense(
    expense_id: str,
    data: dict = {},
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission(PERM_AERIAL_FINANCE)),
    request: Request = None,
):
    svc = _svc(db, current_user, request)
    result = await svc.reimburse_expense(expense_id, data.get("remark", ""))
    return success(result)


# ── 人员工资 ──────────────────────────────────────────────────────────────

@wage_router.get("")
async def list_wages(
    wage_month: str = Query(""),
    personnel_id: str = Query(""),
    payment_status: str = Query(""),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission(PERM_AERIAL_READ)),
    request: Request = None,
):
    svc = _svc(db, current_user, request)
    items, total = await svc.list_wages(page=page, page_size=page_size, wage_month=wage_month, personnel_id=personnel_id, payment_status=payment_status)
    return success_paginated(items, total, page, page_size)


@wage_router.post("")
async def create_wage(
    data: dict,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission(PERM_AERIAL_WAGE)),
    request: Request = None,
):
    svc = _svc(db, current_user, request)
    result = await svc.create_wage(data)
    return success(result)


@wage_router.post("/{wage_id}/pay")
async def pay_wage(
    wage_id: str,
    data: dict = {},
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission(PERM_AERIAL_FINANCE)),
    request: Request = None,
):
    svc = _svc(db, current_user, request)
    try:
        result = await svc.pay_wage(wage_id, data.get("remark", ""))
        return success(result)
    except ValueError as error:
        await db.rollback()
        return {"code": 40001, "message": str(error), "data": None}


# ── 车辆费用 ────────────────────────────────────────────────────────────────

@cost_router.get("")
async def list_costs(
    date_from: str = Query(""),
    date_to: str = Query(""),
    cost_type: str = Query(""),
    aerial_vehicle_id: str = Query(""),
    ledger_id: str = Query(""),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission(PERM_AERIAL_READ)),
    request: Request = None,
):
    svc = _svc(db, current_user, request)
    items, total = await svc.list_costs(
        page=page, page_size=page_size,
        date_from=date_from, date_to=date_to, cost_type=cost_type,
        aerial_vehicle_id=aerial_vehicle_id, ledger_id=ledger_id,
    )
    return success_paginated(items, total, page, page_size)


@cost_router.post("")
async def create_cost(
    data: dict,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission(PERM_AERIAL_CREATE)),
    request: Request = None,
):
    svc = _svc(db, current_user, request)
    result = await svc.create_cost(data)
    return success(result)


@cost_router.patch("/{cost_id}")
async def update_cost(
    cost_id: str,
    data: dict,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission(PERM_AERIAL_UPDATE)),
    request: Request = None,
):
    svc = _svc(db, current_user, request)
    try:
        result = await svc.update_cost(cost_id, data)
        return success(result)
    except ValueError as e:
        raise HTTPException(status_code=404 if "不存在" in str(e) else 409, detail=str(e))


@cost_router.delete("/{cost_id}")
async def delete_cost(
    cost_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission(PERM_AERIAL_DELETE)),
    request: Request = None,
):
    svc = _svc(db, current_user, request)
    try:
        result = await svc.delete_cost(cost_id)
        return success(result)
    except ValueError as e:
        raise HTTPException(status_code=404 if "不存在" in str(e) else 409, detail=str(e))


# ── 安全检查 ────────────────────────────────────────────────────────────────

@safety_router.get("")
async def list_safety_checks(
    ledger_id: str = Query(..., description="台账ID"),
    check_type: str = Query(""),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission(PERM_AERIAL_READ)),
    request: Request = None,
):
    svc = _svc(db, current_user, request)
    items = await svc.list_safety_checks(ledger_id, check_type or None)
    return success(items)


@safety_router.post("")
async def create_safety_check(
    data: dict,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission(PERM_AERIAL_CREATE)),
    request: Request = None,
):
    svc = _svc(db, current_user, request)
    result = await svc.create_safety_check(data)
    return success(result)


# ── 附件 ────────────────────────────────────────────────────────────────────

@attachment_router.get("")
async def list_attachments(
    ledger_id: str = Query(..., description="台账ID"),
    attachment_type: str = Query(""),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission(PERM_AERIAL_READ)),
    request: Request = None,
):
    svc = _svc(db, current_user, request)
    items = await svc.list_attachments(ledger_id, attachment_type or None)
    return success(items)


@attachment_router.post("")
async def create_attachment(
    data: dict,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission(PERM_AERIAL_CREATE)),
    request: Request = None,
):
    svc = _svc(db, current_user, request)
    result = await svc.create_attachment(data)
    return success(result)


@attachment_router.delete("/{attachment_id}")
async def delete_attachment(
    attachment_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission(PERM_AERIAL_DELETE)),
    request: Request = None,
):
    svc = _svc(db, current_user, request)
    result = await svc.delete_attachment(attachment_id)
    return success(result)


# ── Dashboard ───────────────────────────────────────────────────────────────

@dashboard_router.get("/overview")
async def dashboard_overview(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission(PERM_AERIAL_READ)),
    request: Request = None,
):
    svc = _svc(db, current_user, request)
    result = await svc.get_dashboard_overview()
    return success(result)


@dashboard_router.get("/today")
async def dashboard_today(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission(PERM_AERIAL_READ)),
    request: Request = None,
):
    svc = _svc(db, current_user, request)
    result = await svc.get_today_ledgers()
    return success(result)


@dashboard_router.get("/reminders")
async def dashboard_reminders(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission(PERM_AERIAL_READ)),
    request: Request = None,
):
    svc = _svc(db, current_user, request)
    result = await svc.get_reminders()
    return success(result)


# ── 报表 ────────────────────────────────────────────────────────────────────

@report_router.get("/daily")
async def report_daily(
    date: str = Query(..., description="日期 YYYY-MM-DD"),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission(PERM_AERIAL_READ)),
    request: Request = None,
):
    svc = _svc(db, current_user, request)
    result = await svc.get_report_daily(date)
    return success(result)


@report_router.get("/monthly")
async def report_monthly(
    month: str = Query(..., description="月份 YYYY-MM"),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission(PERM_AERIAL_READ)),
    request: Request = None,
):
    svc = _svc(db, current_user, request)
    result = await svc.get_report_monthly(month)
    return success(result)


@profit_router.post("/preview")
async def preview_profits(
    request: Request,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission(PERM_AERIAL_FINANCE)),
):
    return success(await _svc(db, current_user, request).preview_profits())


@report_router.get("/receivables")
async def report_receivables(
    date_from: str = Query(""),
    date_to: str = Query(""),
    customer_name: str = Query(""),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission(PERM_AERIAL_READ)),
    request: Request = None,
):
    svc = _svc(db, current_user, request)
    result = await svc.get_report_receivables(
        page, page_size, date_from=date_from, date_to=date_to, customer_name=customer_name,
    )
    return success(result)


@report_router.get("/reimbursements")
async def report_reimbursements(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission(PERM_AERIAL_READ)),
    request: Request = None,
):
    svc = _svc(db, current_user, request)
    result = await svc.get_report_reimbursements(page, page_size)
    return success(result)


@report_router.get("/costs")
async def report_costs(
    month: str = Query(""),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission(PERM_AERIAL_READ)),
    request: Request = None,
):
    svc = _svc(db, current_user, request)
    result = await svc.get_report_costs(month or None)
    return success(result)


@report_router.get("/personnel-summary")
async def report_personnel_summary(
    month: str = Query(..., description="月份 YYYY-MM"),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission(PERM_AERIAL_READ)),
    request: Request = None,
):
    svc = _svc(db, current_user, request)
    result = await svc.get_report_personnel_summary(month)
    return success(result)


@report_router.get("/export/ledgers")
async def export_ledgers(
    start_date: str = Query(..., description="开始日期 YYYY-MM-DD"),
    end_date: str = Query(..., description="结束日期 YYYY-MM-DD"),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission(PERM_AERIAL_READ)),
    request: Request = None,
):
    """导出台账为 Excel"""
    from fastapi.responses import StreamingResponse
    from openpyxl import Workbook
    from openpyxl.styles import Font, Alignment
    import io

    svc = _svc(db, current_user, request)
    # 服务层把 filters 原样透传给 repo，repo 只认 date_from/date_to（此前传 start_date 会 TypeError 导致导出失败）
    items, _ = await svc.list_ledgers(page=1, page_size=10000, date_from=start_date, date_to=end_date)

    wb = Workbook()
    ws = wb.active
    ws.title = "出车台账"

    headers = ["台账编号", "日期", "车牌号", "人员", "客户", "作业地点", "计费方式", "数量", "作业类型",
               "应收", "实收", "未收", "工资", "报销", "毛利", "收款状态"]
    ws.append(headers)
    for cell in ws[1]:
        cell.font = Font(bold=True)

    for item in items:
        ws.append([
            item.get("ledger_no"), item.get("work_date"), item.get("plate_number"),
            item.get("name"), item.get("customer_name"), item.get("work_location"),
            item.get("billing_method"), item.get("quantity"),
            item.get("work_type"), item.get("receivable_amount"), item.get("received_amount"),
            item.get("unpaid_amount"), item.get("personnel_wage_amount"),
            item.get("reimbursement_amount"), item.get("gross_profit"),
            item.get("payment_status"),
        ])

    output = io.BytesIO()
    wb.save(output)
    output.seek(0)

    filename = f"出车台账_{start_date}_{end_date}.xlsx"
    return StreamingResponse(
        output,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(filename)}"}
    )


@report_router.get("/export/wages")
async def export_wages(
    month: str = Query(..., description="月份 YYYY-MM"),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission(PERM_AERIAL_READ)),
    request: Request = None,
):
    """导出工资为 Excel"""
    from fastapi.responses import StreamingResponse
    from openpyxl import Workbook
    from openpyxl.styles import Font
    import io

    svc = _svc(db, current_user, request)
    items, _ = await svc.list_wages(page=1, page_size=10000, wage_month=month)

    wb = Workbook()
    ws = wb.active
    ws.title = "人员工资"

    headers = ["工资月份", "人员", "工资类型", "基本工资", "出车工资", "计时工资",
               "提成", "补贴", "扣款", "实发工资", "发放状态"]
    ws.append(headers)
    for cell in ws[1]:
        cell.font = Font(bold=True)

    for item in items:
        ws.append([
            item.get("wage_month"), item.get("name"), item.get("wage_type"),
            item.get("base_wage"), item.get("trip_wage"), item.get("hourly_wage"),
            item.get("commission_amount"), item.get("allowance_amount"),
            item.get("deduction_amount"), item.get("final_wage_amount"),
            item.get("payment_status"),
        ])

    output = io.BytesIO()
    wb.save(output)
    output.seek(0)

    filename = f"人员工资_{month}.xlsx"
    return StreamingResponse(
        output,
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{filename}"}
    )


# ── Agent 草稿路由 ──────────────────────────────────────────────────────────

agent_router = APIRouter(prefix="/aerial/agent", tags=["高空车Agent"])


def _agent_svc(db, current_user, request):
    from app.services.aerial_agent_service import AerialAgentService
    ip = request.client.host if request and request.client else ""
    return AerialAgentService(db, current_user, ip)


@agent_router.post("/messages/ingest")
async def agent_ingest_message(
    data: AerialAgentMessageIngest,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission(PERM_AERIAL_CREATE)),
    request: Request = None,
):
    """接收 Agent 消息，识别意图并生成草稿"""
    svc = _agent_svc(db, current_user, request)
    result = await svc.ingest_message(data.model_dump())
    return success(result)


@agent_router.get("/drafts")
async def agent_list_drafts(
    status: Optional[str] = Query(None, description="草稿状态: pending/confirmed/rejected/expired"),
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=100),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission(PERM_AERIAL_READ)),
    request: Request = None,
):
    """列出 Agent 草稿"""
    svc = _agent_svc(db, current_user, request)
    skip = (page - 1) * page_size
    rows, total = await svc.list_drafts(status=status, skip=skip, limit=page_size)
    items = []
    for r in rows:
        extracted = {}
        if r.extracted_json:
            try:
                extracted = json.loads(r.extracted_json)
            except Exception:
                pass
        items.append({
            "id": str(r.id),
            "platform": r.platform,
            "conversation_id": r.conversation_id,
            "sender_id": r.sender_id,
            "sender_name": r.sender_name,
            "raw_message": r.raw_message,
            "intent": r.intent,
            "confidence": r.confidence,
            "risk_level": r.risk_level,
            "extracted": extracted,
            "suggested_action": r.suggested_action,
            "status": r.status,
            "confirmed_by": str(r.confirmed_by) if r.confirmed_by else None,
            "confirmed_at": r.confirmed_at.isoformat() if r.confirmed_at else None,
            "reject_reason": r.reject_reason,
            "created_ledger_id": str(r.created_ledger_id) if r.created_ledger_id else None,
            "created_expense_id": str(r.created_expense_id) if r.created_expense_id else None,
            "created_cost_id": str(r.created_cost_id) if r.created_cost_id else None,
            "created_at": r.created_at.isoformat() if r.created_at else "",
        })
    return success_paginated(items, total, page, page_size)


@agent_router.get("/drafts/{draft_id}")
async def agent_get_draft(
    draft_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission(PERM_AERIAL_READ)),
    request: Request = None,
):
    """获取草稿详情"""
    svc = _agent_svc(db, current_user, request)
    r = await svc.get_draft(_uuid.UUID(draft_id))
    if not r:
        raise HTTPException(status_code=404, detail="草稿不存在")
    extracted = {}
    if r.extracted_json:
        try:
            extracted = json.loads(r.extracted_json)
        except Exception:
            pass
    return success({
        "id": str(r.id),
        "platform": r.platform,
        "conversation_id": r.conversation_id,
        "sender_id": r.sender_id,
        "sender_name": r.sender_name,
        "raw_message": r.raw_message,
        "intent": r.intent,
        "confidence": r.confidence,
        "risk_level": r.risk_level,
        "extracted": extracted,
        "suggested_action": r.suggested_action,
        "status": r.status,
        "confirmed_by": str(r.confirmed_by) if r.confirmed_by else None,
        "confirmed_at": r.confirmed_at.isoformat() if r.confirmed_at else None,
        "reject_reason": r.reject_reason,
        "created_ledger_id": str(r.created_ledger_id) if r.created_ledger_id else None,
        "created_expense_id": str(r.created_expense_id) if r.created_expense_id else None,
        "created_cost_id": str(r.created_cost_id) if r.created_cost_id else None,
        "created_at": r.created_at.isoformat() if r.created_at else "",
    })


@agent_router.post("/drafts/{draft_id}/confirm")
async def agent_confirm_draft(
    draft_id: str,
    data: AerialAgentDraftConfirm = Body(AerialAgentDraftConfirm()),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission(PERM_AERIAL_UPDATE)),
    request: Request = None,
):
    """确认草稿，写入正式台账"""
    svc = _agent_svc(db, current_user, request)
    result = await svc.confirm_draft(_uuid.UUID(draft_id), data.adjustments)
    if not result.get("success"):
        raise HTTPException(status_code=400, detail=result.get("error", "确认失败"))
    return success(result)


@agent_router.post("/drafts/{draft_id}/reject")
async def agent_reject_draft(
    draft_id: str,
    data: AerialAgentDraftReject = Body(AerialAgentDraftReject()),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission(PERM_AERIAL_UPDATE)),
    request: Request = None,
):
    """拒绝草稿"""
    svc = _agent_svc(db, current_user, request)
    result = await svc.reject_draft(_uuid.UUID(draft_id), data.reason)
    if not result.get("success"):
        raise HTTPException(status_code=400, detail=result.get("error", "拒绝失败"))
    return success(result)


# ── 高空作业考勤 ─────────────────────────────────────────────────────────────

@attendance_router.get("")
async def list_attendance(
    target_type: str = Query("", description="考勤对象类型 vehicle/personnel"),
    vehicle_id: str = Query("", description="车辆ID"),
    personnel_id: str = Query("", description="人员ID"),
    date_from: str = Query("", description="开始日期 YYYY-MM-DD"),
    date_to: str = Query("", description="结束日期 YYYY-MM-DD"),
    page: int = Query(1, ge=1),
    page_size: int = Query(1000, ge=1, le=2000),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission(PERM_AERIAL_READ)),
    request: Request = None,
):
    svc = _svc(db, current_user, request)
    items, total = await svc.list_attendance(
        page=page, page_size=page_size,
        target_type=target_type or None, vehicle_id=vehicle_id or None,
        personnel_id=personnel_id or None, date_from=date_from or None, date_to=date_to or None,
    )
    return success_paginated(items, total, page, page_size)


@attendance_router.post("")
async def create_attendance(
    data: dict,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission(PERM_AERIAL_CREATE)),
    request: Request = None,
):
    svc = _svc(db, current_user, request)
    result = await svc.create_attendance(data)
    return success(result)


@attendance_router.patch("/{attendance_id}")
async def update_attendance(
    attendance_id: str,
    data: dict,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission(PERM_AERIAL_UPDATE)),
    request: Request = None,
):
    svc = _svc(db, current_user, request)
    try:
        result = await svc.update_attendance(attendance_id, data)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    return success(result)


@attendance_router.delete("/{attendance_id}")
async def delete_attendance(
    attendance_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission(PERM_AERIAL_DELETE)),
    request: Request = None,
):
    svc = _svc(db, current_user, request)
    try:
        result = await svc.delete_attendance(attendance_id)
    except ValueError as e:
        raise HTTPException(status_code=404, detail=str(e))
    return success(result)
