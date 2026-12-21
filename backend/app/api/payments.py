from app.core.file_security import read_upload
import os
import uuid as _uuid
from datetime import date, datetime, timezone
from typing import Literal

from fastapi import APIRouter, Depends, File, HTTPException, Query, Request, UploadFile
from fastapi.responses import FileResponse
from sqlalchemy.ext.asyncio import AsyncSession
from io import BytesIO
from uuid import UUID

from app.core.config import settings
from app.core.database import get_db
from app.core.file_security import confined_path, safe_upload_name
from app.core.permissions import (
    PERM_COMPANY_ACCOUNT_LEDGER_READ,
    PERM_EXPENSE_CREATE,
    PERM_EXPENSE_DELETE,
    PERM_EXPENSE_READ,
    PERM_EXPENSE_UPDATE,
    PERM_PAYMENT_CREATE,
    PERM_PAYMENT_ALLOCATE,
    PERM_PAYMENT_READ,
    PERM_PAYMENT_VOID,
    PERM_REPORT_VIEW_FINANCIAL,
    PERM_ORDER_READ,
    PERM_STATEMENT_CONFIRM,
    PERM_STATEMENT_CREATE,
    PERM_STATEMENT_READ,
    require_all_permissions,
    require_permission,
    user_has_permission,
)
from app.models.payment import Expense
from app.models.project_cost import ProjectCost
from app.models.task import Attachment
from app.models.user import User
from app.schemas.payment import (
    BankReceiptLink,
    BankReceiptUnlink,
    ContractAllocationAdjustment,
    DebtSettleCreate,
    ExpenseCreate,
    ExpenseDeleteConfirmed,
    ExpenseUpdate,
    PaymentCreate,
    PaymentVoid,
    ProjectCostCreate,
    ProjectCostUpdate,
    StatementCreate,
)
from app.schemas.common import success, success_paginated
from app.services.company_account_service import require_account_selection
from app.services.payment_service import PaymentService, StatementService, ExpenseService
from app.services.contract_allocation_service import ContractAllocationService, AllocationRevisionConflict
from app.services.bank_receipt_service import BankReceiptRevisionConflict, BankReceiptService
from app.services.project_cost_service import ProjectCostService
from app.services.finance_category_service import FinanceCategoryService
from app.services.business_document_service import OrderDataMutationLocked
from app.services.payable_service import PayableService
from app.services.task_service import AttachmentService
from app.services.expenditure_service import ExpenditureFilters, ExpenditureService
from app.services.operation_log_service import log_operation, OBJ_PAYMENT, OBJ_EXPENSE, OBJ_PROJECT_COST, OBJ_CONTRACT, ACTION_CREATE, ACTION_UPDATE, ACTION_DELETE

pay_router = APIRouter(prefix="/payments", tags=["Payments"])
stmt_router = APIRouter(prefix="/statements", tags=["Statements"])
exp_router = APIRouter(prefix="/expenses", tags=["Expenses"], dependencies=[Depends(require_account_selection)])
cost_router = APIRouter(prefix="/project-costs", tags=["Project Costs"], dependencies=[Depends(require_account_selection)])


EXPENSE_ATTACHMENT_MAX_BYTES = 20 * 1024 * 1024
_EXPENSE_ATTACHMENT_RULES = {
    ".jpg": {"extension": ".jpg", "mime": "image/jpeg", "signature": b"\xff\xd8\xff"},
    ".jpeg": {"extension": ".jpg", "mime": "image/jpeg", "signature": b"\xff\xd8\xff"},
    ".png": {"extension": ".png", "mime": "image/png", "signature": b"\x89PNG\r\n\x1a\n"},
    ".webp": {"extension": ".webp", "mime": "image/webp", "signature": b"RIFF"},
    ".pdf": {"extension": ".pdf", "mime": "application/pdf", "signature": b"%PDF"},
}


def _validate_expense_attachment(
    filename: str | None,
    content_type: str | None,
    contents: bytes,
) -> tuple[str, str] | None:
    """Validate a voucher file and return its canonical extension/MIME pair."""
    from pathlib import Path

    suffix = Path(filename or "").suffix.lower()
    rule = _EXPENSE_ATTACHMENT_RULES.get(suffix)
    if rule is None:
        return None
    if not contents:
        return None
    declared_type = (content_type or "").split(";", 1)[0].strip().lower()
    if declared_type and declared_type not in {rule["mime"], "application/octet-stream"}:
        return None
    signature = rule["signature"]
    if suffix == ".webp":
        if len(contents) < 12 or contents[:4] != signature or contents[8:12] != b"WEBP":
            return None
    elif not contents.startswith(signature):
        return None
    return rule["extension"], rule["mime"]


# ── Payments ────────────────────────────────────────────────────────────────

@pay_router.get("/")
async def list_payments(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=200),
    order_id: str | None = None,
    contract_id: str | None = None,
    customer_id: str | None = None,
    is_voided: bool | None = None,
    archived: bool = False,
    exclude_bank_receipts: bool = False,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission(PERM_PAYMENT_READ)),
):
    service = PaymentService(db)
    oid = UUID(order_id) if order_id else None
    contract_uuid = UUID(contract_id) if contract_id else None
    cid = UUID(customer_id) if customer_id else None
    payments, total = await service.list_payments(
        page,
        page_size,
        oid,
        cid,
        is_voided,
        contract_uuid,
        archived=archived,
        exclude_bank_receipts=exclude_bank_receipts,
    )
    return success_paginated(payments, total, page, page_size)


@pay_router.get("/bank-receipts")
async def list_bank_receipts(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=200),
    account_id: UUID | None = None,
    status: Literal["unlinked", "linked", "review"] | None = None,
    start_date: date | None = None,
    end_date: date | None = None,
    keyword: str | None = Query(None, max_length=120),
    contract_id: UUID | None = None,
    order_id: UUID | None = None,
    customer_id: UUID | None = None,
    entry_id: UUID | None = None,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_all_permissions(PERM_PAYMENT_READ, PERM_COMPANY_ACCOUNT_LEDGER_READ)),
):
    try:
        rows, total = await BankReceiptService(db).list_entries(
            page, page_size, account_id=account_id, status=status, start_date=start_date,
            end_date=end_date, keyword=keyword, contract_id=contract_id, order_id=order_id,
            customer_id=customer_id, entry_id=entry_id,
        )
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    return success_paginated(rows, total, page, page_size)


@pay_router.post("/bank-receipts/{entry_id}/link")
async def link_bank_receipt(
    entry_id: UUID,
    data: BankReceiptLink,
    request: Request,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_all_permissions(
        PERM_PAYMENT_READ, PERM_COMPANY_ACCOUNT_LEDGER_READ, PERM_PAYMENT_CREATE,
    )),
):
    try:
        payment = await BankReceiptService(db).link(
            entry_id, data.contract_id, data.order_id, expected_amount=data.expected_amount,
            expected_date=data.expected_date, created_by=current_user.id,
        )
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    await log_operation(
        db, current_user.id, current_user.real_name or current_user.username,
        OBJ_PAYMENT, UUID(payment["id"]), "link_bank_receipt",
        ip_address=request.client.host if request.client else None,
        after_data={
            "bank_ledger_entry_id": str(entry_id), "contract_id": str(data.contract_id),
            "amount": payment["amount"], "payment_no": payment["payment_no"],
            "allocations": payment["allocations"],
        },
    )
    return success(payment)


@pay_router.get("/bank-receipts/{entry_id}/unlink-preview")
async def preview_unlink_bank_receipt(
    entry_id: UUID,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_all_permissions(
        PERM_PAYMENT_READ, PERM_COMPANY_ACCOUNT_LEDGER_READ, PERM_PAYMENT_VOID,
    )),
):
    try:
        return success(await BankReceiptService(db).preview_unlink(entry_id))
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc


@pay_router.post("/bank-receipts/{entry_id}/unlink")
async def unlink_bank_receipt(
    entry_id: UUID,
    data: BankReceiptUnlink,
    request: Request,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_all_permissions(
        PERM_PAYMENT_READ, PERM_COMPANY_ACCOUNT_LEDGER_READ, PERM_PAYMENT_VOID,
    )),
):
    try:
        payment = await BankReceiptService(db).unlink(
            entry_id, data.payment_id, data.reason, expected_revision=data.expected_revision,
        )
    except BankReceiptRevisionConflict as exc:
        raise HTTPException(409, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    await log_operation(
        db, current_user.id, current_user.real_name or current_user.username,
        OBJ_PAYMENT, data.payment_id, "unlink_bank_receipt",
        ip_address=request.client.host if request.client else None,
        before_data={
            "bank_ledger_entry_id": str(entry_id), "contract_id": payment["contract_id"],
            "amount": payment["amount"], "allocations": payment["allocations"],
        },
        after_data={"reason": data.reason.strip()},
    )
    return success(payment)


@pay_router.get("/contracts/{contract_id}/allocation-adjustments")
async def get_contract_allocation_adjustment(
    contract_id: UUID,
    payment_id: UUID | None = None,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_all_permissions(PERM_PAYMENT_READ, PERM_REPORT_VIEW_FINANCIAL)),
):
    try:
        plan = await ContractAllocationService(db).get_plan(contract_id, payment_id)
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    return success(plan)


@pay_router.patch("/contracts/{contract_id}/allocation-adjustments")
async def adjust_contract_payment_allocations(
    contract_id: UUID,
    data: ContractAllocationAdjustment,
    request: Request,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_all_permissions(
        PERM_PAYMENT_READ, PERM_PAYMENT_ALLOCATE, PERM_REPORT_VIEW_FINANCIAL,
    )),
):
    try:
        result = await ContractAllocationService(db).adjust(
            contract_id, data.model_dump(), current_user.id,
        )
    except AllocationRevisionConflict as exc:
        raise HTTPException(409, str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(422, str(exc)) from exc
    await log_operation(
        db,
        current_user.id,
        current_user.real_name or current_user.username,
        OBJ_CONTRACT,
        contract_id,
        "allocation_adjustment",
        ip_address=request.client.host if request.client else None,
        before_data=result["before"],
        after_data=result["after"],
    )
    return success(result["plan"])


@pay_router.get("/{payment_id}")
async def get_payment(
    payment_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission(PERM_PAYMENT_READ)),
):
    service = PaymentService(db)
    payment = await service.get_payment(UUID(payment_id))
    if not payment:
        return {"code": 40401, "message": "收款记录不存在", "data": None}
    return success(payment)


@pay_router.post("/")
async def create_payment(
    data: PaymentCreate,
    request: Request,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission(PERM_PAYMENT_CREATE)),
):
    service = PaymentService(db)
    payment = await service.create_payment(data.model_dump(), current_user.id)
    await log_operation(db, current_user.id, current_user.real_name or current_user.username,
                        OBJ_PAYMENT, UUID(payment["id"]), ACTION_CREATE,
                        ip_address=request.client.host if request.client else None,
                        after_data={"payment_no": payment["payment_no"], "amount": payment["amount"]})
    return success(payment)


@pay_router.post("/{payment_id}/void")
async def void_payment(
    payment_id: str,
    data: PaymentVoid,
    request: Request,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission(PERM_PAYMENT_VOID)),
):
    service = PaymentService(db)
    pid = UUID(payment_id)
    payment = await service.void_payment(pid, data.void_reason)
    await log_operation(db, current_user.id, current_user.real_name or current_user.username,
                        OBJ_PAYMENT, pid, "void",
                        ip_address=request.client.host if request.client else None,
                        after_data={"void_reason": data.void_reason})
    return success(payment)


@pay_router.post("/{payment_id}/upload-receipt")
async def upload_receipt(
    payment_id: str,
    file: UploadFile = File(...),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission(PERM_PAYMENT_CREATE)),
):
    import os, uuid as _uuid
    from datetime import datetime, timezone
    from sqlalchemy import update
    from app.core.config import settings
    from app.models.payment import Payment as PaymentModel

    p = await PaymentService(db).repo.get_by_id(UUID(payment_id), for_update=True)
    if not p:
        return {"code": 40401, "message": "收款记录不存在", "data": None}
    if p.archive_batch_id:
        raise HTTPException(409, "历史归档收款仅供核对")

    ext = file.filename.rsplit(".", 1)[-1] if file.filename and "." in file.filename else "bin"
    month_dir = datetime.now(timezone.utc).strftime("%Y%m")
    dest_dir = os.path.join(settings.LOCAL_UPLOAD_DIR, month_dir)
    os.makedirs(dest_dir, exist_ok=True)
    stored_name = f"{_uuid.uuid4()}.{ext}"
    file_path = os.path.join(dest_dir, stored_name)
    contents = await read_upload(file)
    from app.core.file_security import validate_attachment_content
    validate_attachment_content(file.filename, contents)
    with open(file_path, "wb") as f:
        f.write(contents)
    await file.close()

    rel_path = f"{month_dir}/{stored_name}"
    await db.execute(
        update(PaymentModel).where(PaymentModel.id == p.id).values(receipt_url=rel_path)
    )
    await db.flush()
    return success({"file_path": rel_path})


# ── Statements ──────────────────────────────────────────────────────────────

@stmt_router.get("/")
async def list_statements(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=200),
    customer_id: str | None = None,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission(PERM_STATEMENT_READ)),
):
    service = StatementService(db)
    cid = UUID(customer_id) if customer_id else None
    stmts, total = await service.list_statements(page, page_size, cid)
    return success_paginated(stmts, total, page, page_size)


@stmt_router.get("/{statement_id}")
async def get_statement(
    statement_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission(PERM_STATEMENT_READ)),
):
    service = StatementService(db)
    stmt = await service.get_statement(UUID(statement_id))
    if not stmt:
        return {"code": 40401, "message": "对账单不存在", "data": None}
    return success(stmt)


@stmt_router.post("/")
async def create_statement(
    data: StatementCreate,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission(PERM_STATEMENT_CREATE)),
):
    service = StatementService(db)
    stmt = await service.create_statement(data.model_dump())
    return success(stmt)


@stmt_router.post("/{statement_id}/confirm")
async def confirm_statement(
    statement_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission(PERM_STATEMENT_CONFIRM)),
):
    service = StatementService(db)
    stmt = await service.confirm_statement(UUID(statement_id), current_user.id)
    return success(stmt)


# ── Expenses ────────────────────────────────────────────────────────────────

@exp_router.get("/ledger")
@exp_router.get("/disbursements")
async def list_expenditure(
    request: Request,
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=200),
    source_type: Literal["expense", "project_cost", "outsource"] | None = None,
    keyword: str | None = Query(None, max_length=128),
    category: str | None = Query(None, max_length=64),
    supplier_id: UUID | None = None,
    document_id: UUID | None = None,
    start_date: date | None = None,
    end_date: date | None = None,
    payment_account_id: UUID | None = None,
    account_unassigned: bool = False,
    vehicle_type: Literal["ordinary", "aerial"] | None = None,
    vehicle_id: UUID | None = None,
    person_id: UUID | None = None,
    ownership_month: str | None = None,
    link_state: Literal["linked", "pending", "unlinked"] | None = None,
    outstanding_only: bool = False,
    date_status: Literal["all", "confirmed", "unverified"] = "all",
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission(PERM_EXPENSE_READ)),
):
    try:
        filters = ExpenditureFilters(
            source_type,
            keyword,
            category,
            supplier_id,
            document_id,
            start_date,
            end_date,
            date_status,
            payment_account_id,
            account_unassigned,
            outstanding_only,
            {
                "vehicle_type": vehicle_type,
                "vehicle_id": vehicle_id,
                "person_id": person_id,
                "ownership_month": ownership_month,
                "link_state": link_state,
            },
        )
        view = "ledger" if request.url.path.endswith("/ledger") else "disbursements"
        return success(await ExpenditureService(db, current_user).list_records(view, page, page_size, filters))
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@exp_router.get("/")
async def list_expenses(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=200),
    category: str | None = None,
    start_date: str | None = None,
    end_date: str | None = None,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission(PERM_EXPENSE_READ)),
):
    service = ExpenseService(db)
    expenses, total = await service.list_expenses(page, page_size, category, start_date, end_date)
    return success_paginated(expenses, total, page, page_size)


@exp_router.get("/{expense_id}/attachments")
async def list_expense_attachments(
    expense_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission(PERM_EXPENSE_READ)),
):
    try:
        expense_uuid = UUID(expense_id)
    except ValueError:
        return {"code": 40001, "message": "支出编号无效", "data": None}
    expense = await db.get(Expense, expense_uuid)
    if expense is None or expense.deleted_at is not None:
        return {"code": 40401, "message": "支出记录不存在", "data": None}
    attachments = await AttachmentService(db).list_attachments("expense", expense_uuid)
    return success(attachments)


@exp_router.post("/{expense_id}/attachments")
async def upload_expense_attachment(
    expense_id: str,
    file: UploadFile = File(...),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission(PERM_EXPENSE_UPDATE)),
):
    try:
        expense_uuid = UUID(expense_id)
    except ValueError:
        return {"code": 40001, "message": "支出编号无效", "data": None}
    expense = await db.get(Expense, expense_uuid)
    if expense is None or expense.deleted_at is not None:
        return {"code": 40401, "message": "支出记录不存在", "data": None}

    original_filename = file.filename
    declared_content_type = file.content_type
    contents = await file.read(EXPENSE_ATTACHMENT_MAX_BYTES + 1)
    await file.close()
    if len(contents) > EXPENSE_ATTACHMENT_MAX_BYTES:
        return {"code": 41301, "message": "凭证文件不能超过20MB", "data": None}
    validated = _validate_expense_attachment(original_filename, declared_content_type, contents)
    if validated is None:
        return {"code": 40001, "message": "凭证仅支持有效的 JPG、PNG、WEBP 或 PDF 文件", "data": None}

    extension, canonical_type = validated
    date_dir = datetime.now(timezone.utc).strftime("%Y%m")
    dest_dir = os.path.join(settings.LOCAL_UPLOAD_DIR, date_dir)
    os.makedirs(dest_dir, mode=0o750, exist_ok=True)
    os.chmod(dest_dir, 0o750)
    stored_name = f"{_uuid.uuid4().hex}{extension}"
    stored_path = os.path.join(dest_dir, stored_name)
    relative_path = f"{date_dir}/{stored_name}"
    _, display_name = safe_upload_name(original_filename, "expense_receipt")

    try:
        with open(stored_path, "wb") as output:
            output.write(contents)
        os.chmod(stored_path, 0o640)
        attachment = await AttachmentService(db).add_attachment(
            related_type="expense",
            related_id=expense_uuid,
            data={
                "filename": display_name,
                "file_path": relative_path,
                "file_size": len(contents),
                "file_type": canonical_type,
                "category": "receipt",
            },
            uploaded_by=current_user.id,
        )
        await log_operation(
            db,
            current_user.id,
            current_user.real_name or current_user.username,
            OBJ_EXPENSE,
            expense_uuid,
            ACTION_CREATE,
            after_data={
                "attachment_id": attachment["id"],
                "filename": display_name,
                "file_size": len(contents),
                "category": "receipt",
            },
        )
        return success(attachment)
    except Exception:
        if os.path.isfile(stored_path):
            os.remove(stored_path)
        raise


@exp_router.get("/{expense_id}/attachments/{attachment_id}/file")
async def read_expense_attachment_file(
    expense_id: str,
    attachment_id: str,
    download: bool = Query(False),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission(PERM_EXPENSE_READ)),
):
    del current_user
    try:
        expense_uuid = UUID(expense_id)
        attachment_uuid = UUID(attachment_id)
    except ValueError:
        raise HTTPException(status_code=404, detail="支出凭证不存在")
    expense = await db.get(Expense, expense_uuid)
    attachment = await db.get(Attachment, attachment_uuid)
    if (
        expense is None
        or expense.deleted_at is not None
        or attachment is None
        or attachment.related_type != "expense"
        or attachment.related_id != expense_uuid
    ):
        raise HTTPException(status_code=404, detail="支出凭证不存在")
    try:
        stored_path = confined_path(settings.LOCAL_UPLOAD_DIR, attachment.file_path)
    except HTTPException:
        raise HTTPException(status_code=404, detail="支出凭证不存在")
    if not os.path.isfile(stored_path):
        raise HTTPException(status_code=404, detail="凭证文件不存在")
    media_type = (attachment.file_type or "application/octet-stream").split(";", 1)[0]
    return FileResponse(
        stored_path,
        media_type=media_type,
        filename=attachment.filename,
        content_disposition_type="attachment" if download else "inline",
    )


@exp_router.delete("/{expense_id}/attachments/{attachment_id}")
async def delete_expense_attachment(
    expense_id: str,
    attachment_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission(PERM_EXPENSE_DELETE)),
):
    try:
        expense_uuid = UUID(expense_id)
        attachment_uuid = UUID(attachment_id)
    except ValueError:
        return {"code": 40001, "message": "支出凭证编号无效", "data": None}
    expense = await db.get(Expense, expense_uuid)
    attachment = await db.get(Attachment, attachment_uuid)
    if (
        expense is None
        or expense.deleted_at is not None
        or attachment is None
        or attachment.related_type != "expense"
        or attachment.related_id != expense_uuid
    ):
        return {"code": 40401, "message": "支出凭证不存在", "data": None}

    relative_path = attachment.file_path
    filename = attachment.filename
    await db.delete(attachment)
    await db.flush()
    try:
        stored_path = confined_path(settings.LOCAL_UPLOAD_DIR, relative_path)
        if os.path.isfile(stored_path):
            os.remove(stored_path)
    except HTTPException:
        pass
    await log_operation(
        db,
        current_user.id,
        current_user.real_name or current_user.username,
        OBJ_EXPENSE,
        expense_uuid,
        ACTION_DELETE,
        after_data={"attachment_id": attachment_id, "filename": filename},
    )
    return success(None)


@exp_router.get("/{expense_id}")
async def get_expense(
    expense_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission(PERM_EXPENSE_READ)),
):
    service = ExpenseService(db)
    expense = await service.get_expense(UUID(expense_id))
    if not expense:
        return {"code": 40401, "message": "支出记录不存在", "data": None}
    return success(expense)


@exp_router.post("/")
async def create_expense(
    data: ExpenseCreate,
    request: Request,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission(PERM_EXPENSE_CREATE)),
):
    service = ExpenseService(db)
    try:
        async with db.begin_nested():
            expense = await service.create_expense(data.model_dump(), current_user.id)
    except ValueError as e:
        return {"code": 40001, "message": str(e), "data": None}
    await log_operation(db, current_user.id, current_user.real_name or current_user.username,
                        OBJ_EXPENSE, UUID(expense["id"]), ACTION_CREATE,
                        ip_address=request.client.host if request.client else None,
                        after_data={"expense_no": expense["expense_no"], "amount": expense["amount"]})
    return success(expense)


@exp_router.put("/{expense_id}")
async def update_expense(
    expense_id: str,
    data: ExpenseUpdate,
    request: Request,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission(PERM_EXPENSE_UPDATE)),
):
    service = ExpenseService(db)
    eid = UUID(expense_id)
    try:
        async with db.begin_nested():
            expense = await service.update_expense(
                eid, data.model_dump(exclude_unset=True)
            )
    except ValueError as e:
        return {"code": 40001, "message": str(e), "data": None}
    await log_operation(db, current_user.id, current_user.real_name or current_user.username,
                        OBJ_EXPENSE, eid, ACTION_UPDATE,
                        ip_address=request.client.host if request.client else None)
    return success(expense)


@exp_router.post("/{expense_id}/delete-confirmed")
async def delete_expense_confirmed(
    expense_id: str,
    data: ExpenseDeleteConfirmed,
    request: Request,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(
        require_all_permissions(PERM_EXPENSE_DELETE, PERM_EXPENSE_UPDATE)
    ),
):
    service = ExpenseService(db)
    try:
        eid = UUID(expense_id)
        result = await service.delete_expense_with_payments(
            eid,
            expected_payment_count=data.expected_payment_count,
            expected_paid_amount=data.expected_paid_amount,
        )
    except ValueError as e:
        return {"code": 40001, "message": str(e), "data": None}
    await log_operation(
        db,
        current_user.id,
        current_user.real_name or current_user.username,
        OBJ_EXPENSE,
        eid,
        ACTION_DELETE,
        ip_address=request.client.host if request.client else None,
        after_data={
            "payable_cleanup_confirmed": True,
            "voided_payment_ids": result["payment_ids"],
            "voided_payment_count": result["payment_count"],
            "voided_paid_amount": result["paid_amount"],
            "void_reason": "随支出删除自动撤销；用户已确认",
        },
    )
    return success(result)


@exp_router.delete("/{expense_id}")
async def delete_expense(
    expense_id: str,
    request: Request,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission(PERM_EXPENSE_DELETE)),
):
    service = ExpenseService(db)
    try:
        eid = UUID(expense_id)
        await service.delete_expense(eid)
    except ValueError as e:
        return {"code": 40001, "message": str(e), "data": None}
    await log_operation(db, current_user.id, current_user.real_name or current_user.username,
                        OBJ_EXPENSE, eid, ACTION_DELETE,
                        ip_address=request.client.host if request.client else None)
    return success(None)


# ── Project Costs ────────────────────────────────────────────────────────────────

@cost_router.get("/")
async def list_project_costs(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=200),
    order_id: str | None = None,
    quote_id: str | None = None,
    source_type: str | None = None,
    category: str | None = None,
    date_from: str | None = None,
    date_to: str | None = None,
    order_item_id: str | None = None,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission(PERM_EXPENSE_READ)),
):
    service = ProjectCostService(db)
    oid = UUID(order_id) if order_id else None
    qid = UUID(quote_id) if quote_id else None
    item_id = UUID(order_item_id) if order_item_id else None
    costs, total = await service.list_costs(
        page,
        page_size,
        oid,
        qid,
        source_type,
        category,
        date_from,
        date_to,
        item_id,
    )
    return success_paginated(costs, total, page, page_size)


@cost_router.get("/summary")
async def get_project_costs_summary(
    order_ids: str = Query(..., description="Comma-separated order UUIDs"),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission(PERM_EXPENSE_READ)),
):
    service = ProjectCostService(db)
    ids = [UUID(oid.strip()) for oid in order_ids.split(",") if oid.strip()]
    costs = await service.get_costs_summary(ids)
    return success({"costs": costs})


@cost_router.get("/orders/{order_id}/item-summary")
async def get_order_project_cost_item_summary(
    order_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission(PERM_EXPENSE_READ)),
):
    """Get manual project costs split by whole order and order item."""
    service = ProjectCostService(db)
    try:
        summary = await service.get_order_cost_summary(UUID(order_id))
    except ValueError as e:
        return {"code": 40001, "message": str(e), "data": None}
    return success(summary)


@cost_router.get("/template")
async def download_project_cost_template(
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission(PERM_EXPENSE_READ)),
):
    """Download an Excel template for importing project costs."""
    import openpyxl
    from openpyxl.styles import Font, Alignment, PatternFill, Border, Side
    from fastapi.responses import Response

    try:
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = "成本导入模板"

        header_font = Font(name="微软雅黑", bold=True, size=11, color="FFFFFF")
        header_fill = PatternFill(start_color="409EFF", end_color="409EFF", fill_type="solid")
        header_align = Alignment(horizontal="center", vertical="center", wrap_text=True)
        thin_border = Border(
            left=Side(style="thin"), right=Side(style="thin"),
            top=Side(style="thin"), bottom=Side(style="thin"),
        )

        headers = ["分项", "日期", "供应商", "支付金额", "欠款金额", "分类", "付款方式", "支出总额", "摘要"]
        col_widths = [20, 18, 24, 14, 14, 18, 16, 14, 30]

        for col_idx, (header, width) in enumerate(zip(headers, col_widths), 1):
            cell = ws.cell(row=1, column=col_idx, value=header)
            cell.font = header_font
            cell.fill = header_fill
            cell.alignment = header_align
            cell.border = thin_border
            ws.column_dimensions[chr(64 + col_idx)].width = width

        example_data = ["灯箱制作", "2026-07-08", "XX材料供应商", 500.00, 0.00, "材料费", "转账支付", 500.00, "示例数据，可删除"]
        for col_idx, val in enumerate(example_data, 1):
            cell = ws.cell(row=2, column=col_idx, value=val)
            cell.alignment = Alignment(horizontal="center", vertical="center")
            cell.border = thin_border

        ws.merge_cells("A4:I4")
        category_names = [category.name for category in await FinanceCategoryService(db).list_categories()]
        note_cell = ws.cell(row=4, column=1,
            value=f"说明：支出总额 = 支付金额 + 欠款金额；分类可选值 — {'、'.join(category_names)}；付款方式可选值 — 现金支付、微信支付、支付宝转账、转账支付、对公支付、其它支付；供应商必须先在供应商管理中建立。凭证请在成本记录保存后上传。")
        note_cell.font = Font(name="微软雅黑", size=9, color="999999", italic=True)

        buf = BytesIO()
        wb.save(buf)
        buf.seek(0)
        data = buf.getvalue()

        return Response(
            content=data,
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            headers={
                "Content-Disposition": "attachment; filename=%E9%A1%B9%E7%9B%AE%E6%88%90%E6%9C%AC%E5%AF%BC%E5%85%A5%E6%A8%A1%E6%9D%BF.xlsx",
                "Content-Length": str(len(data)),
            },
        )
    except Exception as e:
        import traceback
        return {"code": 50001, "message": f"生成模板失败: {str(e)}", "detail": traceback.format_exc()}


@cost_router.get("/quotes")
async def list_quotes_for_cost(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=200),
    keyword: str | None = None,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission(PERM_EXPENSE_READ)),
):
    """获取可登记成本的报价单列表"""
    from app.models.business_document import BusinessDocument
    from app.repositories.project_cost_repo import ProjectCostRepository

    from sqlalchemy import or_, select, func

    q = select(BusinessDocument).where(
        BusinessDocument.deleted_at.is_(None),
        BusinessDocument.doc_type == "quote",
        BusinessDocument.status.notin_(["converted", "cancelled"]),
    )
    if keyword:
        fuzzy = f"%{keyword}%"
        q = q.where(
            or_(
                BusinessDocument.doc_no.ilike(fuzzy),
                BusinessDocument.project_name.ilike(fuzzy),
                BusinessDocument.customer_name.ilike(fuzzy),
            )
        )
    count_q = select(func.count()).select_from(q.subquery())
    total = (await db.execute(count_q)).scalar()
    q = q.order_by(BusinessDocument.created_at.desc()).offset((page - 1) * page_size).limit(page_size)
    result = await db.execute(q)
    docs = result.scalars().all()

    # Get cost summaries
    repo = ProjectCostRepository(db)
    doc_ids = [d.id for d in docs]
    cost_map = {}
    if doc_ids:
        cost_map = await repo.get_costs_summary(doc_ids)

    from app.services.business_document_service import BusinessDocumentService

    items = []
    for d in docs:
        item = BusinessDocumentService._to_ref(d)
        # 项目成本额外携带 cost_amount + created_at
        item["cost_amount"] = float(cost_map.get(str(d.id), 0))
        item["created_at"] = d.created_at.isoformat() if d.created_at else None
        items.append(item)
    return success_paginated(items, total, page, page_size)


@cost_router.get("/documents")
async def list_cost_documents(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=200),
    source: Literal["all", "order", "quote"] = "all",
    keyword: str | None = None,
    status: str | None = None,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_all_permissions(PERM_EXPENSE_READ, PERM_ORDER_READ)),
):
    """Return a globally paginated order/quote list for the project-cost overview."""
    from sqlalchemy import and_, func, or_, select

    from app.models.business_document import BusinessDocument
    from app.models.customer import Customer
    from app.repositories.project_cost_repo import ProjectCostRepository
    from app.services.business_document_service import BusinessDocumentService

    query = (
        select(BusinessDocument)
        .outerjoin(Customer, BusinessDocument.customer_id == Customer.id)
        .where(BusinessDocument.deleted_at.is_(None))
    )
    if source == "order":
        query = query.where(BusinessDocument.doc_type == "order")
    elif source == "quote":
        query = query.where(
            BusinessDocument.doc_type == "quote",
            BusinessDocument.status.notin_(["converted", "cancelled"]),
        )
    else:
        query = query.where(
            or_(
                BusinessDocument.doc_type == "order",
                and_(
                    BusinessDocument.doc_type == "quote",
                    BusinessDocument.status.notin_(["converted", "cancelled"]),
                ),
            )
        )

    if status and source != "quote":
        query = query.where(
            BusinessDocument.doc_type == "order",
            BusinessDocument.status == status,
        )
    if keyword and keyword.strip():
        pattern = f"%{keyword.strip()}%"
        query = query.where(
            or_(
                BusinessDocument.doc_no.ilike(pattern),
                BusinessDocument.project_name.ilike(pattern),
                BusinessDocument.customer_name.ilike(pattern),
                Customer.name.ilike(pattern),
            )
        )

    total = (
        await db.execute(select(func.count()).select_from(query.order_by(None).subquery()))
    ).scalar_one()
    result = await db.execute(
        query.order_by(BusinessDocument.created_at.desc(), BusinessDocument.id.desc())
        .offset((page - 1) * page_size)
        .limit(page_size)
    )
    documents = result.scalars().all()

    quote_ids = [document.id for document in documents if document.doc_type == "quote"]
    cost_map = await ProjectCostRepository(db).get_costs_summary(quote_ids) if quote_ids else {}
    items = []
    for document in documents:
        item = BusinessDocumentService._to_ref(
            document,
            current_user if document.doc_type == "order" else None,
        )
        item["created_at"] = document.created_at.isoformat() if document.created_at else None
        if document.doc_type == "quote":
            item["cost_amount"] = float(cost_map.get(str(document.id), 0))
        items.append(item)

    return success_paginated(items, total, page, page_size)


@cost_router.get("/debts/list")
async def list_cost_debts(
    page: int = Query(1, ge=1),
    page_size: int = Query(20, ge=1, le=200),
    keyword: str | None = None,
    is_settled: bool | None = None,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission(PERM_EXPENSE_READ)),
):
    """获取成本欠款清单"""
    service = ProjectCostService(db)
    debts, total = await service.list_debts(page, page_size, keyword, is_settled)
    return success_paginated(debts, total, page, page_size)


@cost_router.post("/{cost_id}/settle-debt")
async def settle_cost_debt(
    cost_id: str,
    data: DebtSettleCreate,
    request: Request,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission(PERM_EXPENSE_UPDATE)),
):
    """兼容旧客户端：将一次性结清转换为应付付款流水。"""
    service = PayableService(db)
    try:
        cost = await service.register_payment(
            "project_cost",
            UUID(cost_id),
            {
                "amount": data.settle_amount,
                "request_id": data.request_id,
                "paid_at": data.paid_at,
                "payment_account_id": data.payment_account_id,
                "payment_method": data.payment_method,
                "remark": data.remark,
            },
            current_user.id,
        )
    except ValueError as e:
        return {"code": 40001, "message": str(e), "data": None}
    await log_operation(db, current_user.id, current_user.real_name or current_user.username,
                        OBJ_PROJECT_COST, UUID(cost_id), "settle_debt",
                        ip_address=request.client.host if request.client else None,
                        after_data={"settle_amount": data.settle_amount, "payment_method": data.payment_method})
    return success(cost)


@cost_router.get("/{cost_id}")
async def get_project_cost(
    cost_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission(PERM_EXPENSE_READ)),
):
    service = ProjectCostService(db)
    cost = await service.get_cost(UUID(cost_id))
    if not cost:
        return {"code": 40401, "message": "项目成本记录不存在", "data": None}
    return success(cost)


@cost_router.post("/")
async def create_project_cost(
    data: ProjectCostCreate,
    request: Request,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission(PERM_EXPENSE_CREATE)),
):
    service = ProjectCostService(db)
    payload = data.model_dump()
    # Validate source_id presence
    source_type = payload.get("source_type", "order")
    if source_type == "quote" and not payload.get("quote_id"):
        return {"code": 40001, "message": "报价单ID不能为空", "data": None}
    if source_type == "order" and not payload.get("order_id"):
        return {"code": 40001, "message": "订单ID不能为空", "data": None}
    try:
        cost = await service.create_cost(payload, current_user.id)
    except OrderDataMutationLocked as e:
        return {"code": 40001, "message": str(e), "data": None}
    except ValueError as e:
        return {"code": 40001, "message": str(e), "data": None}
    await log_operation(db, current_user.id, current_user.real_name or current_user.username,
                        OBJ_PROJECT_COST, UUID(cost["id"]), ACTION_CREATE,
                        ip_address=request.client.host if request.client else None,
                        after_data={
                            "cost_no": cost["cost_no"],
                            "amount": cost["amount"],
                            "category": cost["category"],
                            "order_item_ids": cost.get("order_item_ids", []),
                        })
    # Direct SQL fallback for group_name (session auto-commits on exit)
    if payload.get("group_name"):
        from sqlalchemy import text
        await db.execute(
            text("UPDATE project_costs SET group_name = :gn WHERE id = :cid"),
            {"gn": payload["group_name"], "cid": cost["id"]},
        )
        cost["group_name"] = payload["group_name"]
    return success(cost)


@cost_router.put("/{cost_id}")
async def update_project_cost(
    cost_id: str,
    data: ProjectCostUpdate,
    request: Request,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission(PERM_EXPENSE_UPDATE)),
):
    service = ProjectCostService(db)
    cid = UUID(cost_id)
    try:
        before = await service.get_cost(cid)
        # exclude_unset preserves an explicit null so the service can clear
        # an existing item association back to whole-order scope.
        cost = await service.update_cost(cid, data.model_dump(exclude_unset=True))
    except OrderDataMutationLocked as e:
        return {"code": 40001, "message": str(e), "data": None}
    except ValueError as e:
        return {"code": 40401, "message": str(e), "data": None}
    await log_operation(db, current_user.id, current_user.real_name or current_user.username,
                        OBJ_PROJECT_COST, cid, ACTION_UPDATE,
                        ip_address=request.client.host if request.client else None,
                        before_data={
                            "amount": before.get("amount") if before else None,
                            "order_item_ids": before.get("order_item_ids", []) if before else [],
                        },
                        after_data={
                            "amount": cost.get("amount"),
                            "order_item_ids": cost.get("order_item_ids", []),
                        })
    return success(cost)


@cost_router.delete("/batch")
async def batch_delete_project_costs(
    cost_ids: str,
    request: Request,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission(PERM_EXPENSE_DELETE)),
):
    """Batch delete project costs by comma-separated IDs."""
    service = ProjectCostService(db)
    ids = [UUID(oid.strip()) for oid in cost_ids.split(",") if oid.strip()]
    if not ids:
        return {"code": 40001, "message": "请提供要删除的成本ID", "data": None}
    try:
        deleted = await service.batch_delete_costs(ids)
    except OrderDataMutationLocked as e:
        return {"code": 40001, "message": str(e), "data": None}
    await log_operation(db, current_user.id, current_user.real_name or current_user.username,
                        OBJ_PROJECT_COST, None, ACTION_DELETE,
                        ip_address=request.client.host if request.client else None,
                        after_data={"batch_delete_count": deleted, "ids": cost_ids})
    return success({"deleted": deleted})


@cost_router.delete("/{cost_id}")
async def delete_project_cost(
    cost_id: str,
    request: Request,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission(PERM_EXPENSE_DELETE)),
):
    service = ProjectCostService(db)
    cid = UUID(cost_id)
    try:
        await service.delete_cost(cid)
    except OrderDataMutationLocked as e:
        return {"code": 40001, "message": str(e), "data": None}
    except ValueError as e:
        return {"code": 40401, "message": str(e), "data": None}
    await log_operation(db, current_user.id, current_user.real_name or current_user.username,
                        OBJ_PROJECT_COST, cid, ACTION_DELETE,
                        ip_address=request.client.host if request.client else None)
    return success(None)


@cost_router.post("/import")
async def import_project_costs(
    file: UploadFile = File(...),
    order_id: str | None = None,
    quote_id: str | None = None,
    source_type: str = "order",
    payment_account_id: UUID | None = None,
    request: Request = None,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission(PERM_EXPENSE_CREATE)),
):
    if payment_account_id and not user_has_permission(current_user, "company_account:select"):
        raise HTTPException(403, "没有选择付款账户的权限")
    if not file.filename or not file.filename.endswith(('.xlsx', '.xls')):
        return {"code": 40001, "message": "请上传Excel文件（.xlsx 或 .xls）", "data": None}
    content = await read_upload(file)
    service = ProjectCostService(db)
    try:
        result = await service.import_from_excel(
            BytesIO(content), current_user.id,
            order_id=UUID(order_id) if order_id else None,
            quote_id=UUID(quote_id) if quote_id else None,
            source_type=source_type,
            payment_account_id=payment_account_id,
        )
    except Exception as e:
        return {"code": 40001, "message": f"导入失败: {str(e)}", "data": None}
    await log_operation(db, current_user.id, current_user.real_name or current_user.username,
                        OBJ_PROJECT_COST, None, "import",
                        ip_address=request.client.host if request.client else None,
                        after_data={"created": result["created"], "errors": len(result["errors"])})
    return success(result)


# -- Project Cost Attachments (凭证上传) --

@cost_router.get("/{cost_id}/attachments")
async def list_project_cost_attachments(
    cost_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission(PERM_EXPENSE_READ)),
):
    service = AttachmentService(db)
    atts = await service.list_attachments("project_cost", UUID(cost_id))
    return success(atts)


@cost_router.post("/{cost_id}/upload")
async def upload_project_cost_attachment(
    cost_id: str,
    file: UploadFile = File(...),
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission(PERM_EXPENSE_UPDATE)),
):
    try:
        cost_uuid = UUID(cost_id)
    except ValueError:
        return {"code": 40001, "message": "成本编号无效", "data": None}

    cost = await db.get(ProjectCost, cost_uuid)
    if cost is None or cost.deleted_at is not None:
        return {"code": 40401, "message": "项目成本记录不存在", "data": None}

    original_filename = file.filename
    declared_content_type = file.content_type
    contents = await file.read(EXPENSE_ATTACHMENT_MAX_BYTES + 1)
    await file.close()
    if len(contents) > EXPENSE_ATTACHMENT_MAX_BYTES:
        return {"code": 41301, "message": "凭证文件不能超过20MB", "data": None}

    validated = _validate_expense_attachment(
        original_filename,
        declared_content_type,
        contents,
    )
    if validated is None:
        return {"code": 40001, "message": "凭证仅支持有效的 JPG、PNG、WEBP 或 PDF 文件", "data": None}

    extension, canonical_type = validated
    date_dir = datetime.now(timezone.utc).strftime("%Y%m")
    dest_dir = os.path.join(settings.LOCAL_UPLOAD_DIR, date_dir)
    os.makedirs(dest_dir, mode=0o750, exist_ok=True)
    os.chmod(dest_dir, 0o750)
    stored_name = f"{_uuid.uuid4().hex}{extension}"
    file_path = os.path.join(dest_dir, stored_name)
    _, display_name = safe_upload_name(original_filename, "project_cost_voucher")

    try:
        with open(file_path, "wb") as output:
            output.write(contents)
        os.chmod(file_path, 0o640)

        service = AttachmentService(db)
        att = await service.add_attachment(
            related_type="project_cost",
            related_id=cost_uuid,
            data={
                "filename": display_name,
                "file_path": f"{date_dir}/{stored_name}",
                "file_size": len(contents),
                "file_type": canonical_type,
                "category": "receipt",
            },
            uploaded_by=current_user.id,
        )
        return success(att)
    except Exception:
        if os.path.isfile(file_path):
            os.remove(file_path)
        raise


@cost_router.delete("/attachments/{attachment_id}")
async def delete_project_cost_attachment(
    attachment_id: str,
    db: AsyncSession = Depends(get_db),
    current_user: User = Depends(require_permission(PERM_EXPENSE_DELETE)),
):
    service = AttachmentService(db)
    ok = await service.delete_attachment(UUID(attachment_id))
    if not ok:
        return {"code": 40401, "message": "附件不存在", "data": None}
    return success(None)
