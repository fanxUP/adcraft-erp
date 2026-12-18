from uuid import UUID

from fastapi import APIRouter, Depends

from app.core.database import get_db
from app.core.permissions import require_permission
from app.models.user import User
from app.schemas.common import success
from app.schemas.salary_operation_rule import SalaryOperationRuleCreate, SalaryOperationRuleReview
from app.services.salary_operation_rules import SalaryOperationRuleService

router = APIRouter(prefix="/salary-rules/operation-rules", tags=["Salary operation rules"])


@router.get("")
async def list_operation_rules(
    db=Depends(get_db),
    _user=Depends(require_permission("salary:read")),
):
    return success(await SalaryOperationRuleService(db).list_rules())


@router.post("")
async def create_operation_rule(
    data: SalaryOperationRuleCreate,
    db=Depends(get_db),
    user: User = Depends(require_permission("salary:calculate")),
):
    try:
        result = await SalaryOperationRuleService(db).create(data.model_dump(), user.id)
        return success(result)
    except ValueError as exc:
        await db.rollback()
        return {"code": 40001, "message": str(exc), "data": None}


@router.put("/{rule_id}")
async def update_operation_rule(
    rule_id: UUID,
    data: SalaryOperationRuleCreate,
    db=Depends(get_db),
    _user=Depends(require_permission("salary:calculate")),
):
    try:
        return success(await SalaryOperationRuleService(db).update(rule_id, data.model_dump()))
    except ValueError as exc:
        await db.rollback()
        return {"code": 40001, "message": str(exc), "data": None}


@router.post("/{rule_id}/submit")
async def submit_operation_rule(
    rule_id: UUID,
    db=Depends(get_db),
    _user=Depends(require_permission("salary:calculate")),
):
    try:
        return success(await SalaryOperationRuleService(db).submit(rule_id))
    except ValueError as exc:
        await db.rollback()
        return {"code": 40001, "message": str(exc), "data": None}


@router.post("/{rule_id}/review")
async def review_operation_rule(
    rule_id: UUID,
    data: SalaryOperationRuleReview,
    db=Depends(get_db),
    user: User = Depends(require_permission("salary:calculate")),
):
    try:
        result = await SalaryOperationRuleService(db).review(
            rule_id, user.id, data.decision, data.reason
        )
        return success(result)
    except ValueError as exc:
        await db.rollback()
        return {"code": 40001, "message": str(exc), "data": None}
