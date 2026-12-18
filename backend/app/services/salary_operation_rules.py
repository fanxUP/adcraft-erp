from datetime import datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.models.salary_operation_rule import SalaryOperationRule


class SalaryOperationRuleService:
    """Manage reviewed drafts. Approved drafts remain disabled and payroll-neutral."""

    def __init__(self, db: AsyncSession):
        self.db = db

    async def list_rules(self):
        rows = (
            await self.db.execute(
                select(SalaryOperationRule).order_by(
                    SalaryOperationRule.effective_from.desc(),
                    SalaryOperationRule.rule_type,
                )
            )
        ).scalars().all()
        return [self._to_dict(row) for row in rows]

    async def create(self, data: dict, actor_id: UUID):
        duplicate = await self.db.scalar(
            select(SalaryOperationRule.id).where(
                SalaryOperationRule.rule_type == data["rule_type"],
                SalaryOperationRule.effective_from == data["effective_from"],
            )
        )
        if duplicate:
            raise ValueError("同一规则类型和生效日期已存在记录")
        values = {**data, "reason": data["reason"].strip()}
        row = SalaryOperationRule(
            **values,
            is_enabled=False,
            review_status="draft",
            created_by=actor_id,
        )
        self.db.add(row)
        await self.db.flush()
        return self._to_dict(row)

    async def update(self, rule_id: UUID, data: dict):
        row = await self.db.scalar(
            select(SalaryOperationRule).where(SalaryOperationRule.id == rule_id).with_for_update()
        )
        if not row:
            raise ValueError("作业工资规则不存在")
        if row.review_status not in ("draft", "rejected"):
            raise ValueError("已提交复核的规则不能修改，请创建新版本")
        effective_from = data.get("effective_from", row.effective_from)
        duplicate = await self.db.scalar(
            select(SalaryOperationRule.id).where(
                SalaryOperationRule.rule_type == data.get("rule_type", row.rule_type),
                SalaryOperationRule.effective_from == effective_from,
                SalaryOperationRule.id != row.id,
            )
        )
        if duplicate:
            raise ValueError("同一规则类型和生效日期已存在记录")
        for key, value in data.items():
            if key == "reason":
                value = value.strip()
            setattr(row, key, value)
        row.review_status = "draft"
        row.review_reason = None
        row.reviewed_by = None
        row.reviewed_at = None
        row.is_enabled = False
        await self.db.flush()
        return self._to_dict(row)

    async def submit(self, rule_id: UUID):
        row = await self.db.scalar(
            select(SalaryOperationRule).where(SalaryOperationRule.id == rule_id).with_for_update()
        )
        if not row:
            raise ValueError("作业工资规则不存在")
        if row.review_status not in ("draft", "rejected"):
            raise ValueError("当前规则不能提交复核")
        row.review_status = "pending_review"
        row.review_reason = None
        await self.db.flush()
        return self._to_dict(row)

    async def review(self, rule_id: UUID, reviewer_id: UUID, decision: str, reason: str):
        row = await self.db.scalar(
            select(SalaryOperationRule).where(SalaryOperationRule.id == rule_id).with_for_update()
        )
        if not row:
            raise ValueError("作业工资规则不存在")
        if row.review_status != "pending_review":
            raise ValueError("规则尚未提交或已完成复核")
        if row.created_by == reviewer_id:
            raise ValueError("规则提交人不能复核自己的规则")
        if decision not in ("approved", "rejected"):
            raise ValueError("复核结论无效")
        reason = (reason or "").strip()
        if not reason:
            raise ValueError("复核须填写说明")
        row.review_status = decision
        row.review_reason = reason
        row.reviewed_by = reviewer_id
        row.reviewed_at = datetime.now()
        row.is_enabled = False
        await self.db.flush()
        return self._to_dict(row)

    @staticmethod
    def _to_dict(row):
        return {
            "id": row.id,
            "rule_type": row.rule_type,
            "name": row.name,
            "calculation_method": row.calculation_method,
            "amount": row.amount,
            "rate": row.rate,
            "monthly_cap": row.monthly_cap,
            "effective_from": row.effective_from,
            "effective_to": row.effective_to,
            "is_enabled": False,
            "review_status": row.review_status,
            "reason": row.reason,
            "review_reason": row.review_reason,
            "created_by": row.created_by,
            "reviewed_by": row.reviewed_by,
            "reviewed_at": row.reviewed_at.isoformat() if row.reviewed_at else None,
            "payroll_effect": False,
        }
