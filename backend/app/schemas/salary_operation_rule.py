from datetime import date
from decimal import Decimal
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, Field, model_validator


RuleType = Literal["aerial_allowance", "commission", "dispatch_allowance"]
CalculationMethod = Literal["fixed", "per_trip", "percentage"]


class SalaryOperationRuleCreate(BaseModel):
    rule_type: RuleType
    name: str = Field(min_length=1, max_length=128)
    calculation_method: CalculationMethod
    amount: Decimal = Field(default=Decimal("0.00"), ge=0, max_digits=14, decimal_places=2)
    rate: Decimal | None = Field(default=None, ge=0, le=100, max_digits=8, decimal_places=4)
    monthly_cap: Decimal | None = Field(default=None, ge=0, max_digits=14, decimal_places=2)
    effective_from: date
    effective_to: date | None = None
    reason: str = Field(min_length=2, max_length=2000)

    @model_validator(mode="after")
    def validate_formula(self):
        if self.effective_to and self.effective_to < self.effective_from:
            raise ValueError("规则结束日期不能早于生效日期")
        if self.calculation_method == "percentage":
            if self.rate is None or self.rate <= 0:
                raise ValueError("比例规则须填写大于0且不超过100的比例")
            if self.amount != 0:
                raise ValueError("比例规则金额字段须为0")
        elif self.amount <= 0 or self.rate is not None:
            raise ValueError("固定金额或按趟规则须填写金额，且不能填写比例")
        return self


class SalaryOperationRuleReview(BaseModel):
    decision: Literal["approved", "rejected"]
    reason: str = Field(min_length=2, max_length=2000)


class SalaryOperationRuleResponse(BaseModel):
    id: UUID
    rule_type: RuleType
    name: str
    calculation_method: CalculationMethod
    amount: Decimal
    rate: Decimal | None
    monthly_cap: Decimal | None
    effective_from: date
    effective_to: date | None
    is_enabled: bool
    review_status: Literal["draft", "pending_review", "approved", "rejected"]
    reason: str
    review_reason: str | None
    created_by: UUID | None
    reviewed_by: UUID | None
    reviewed_at: str | None
    payroll_effect: Literal[False] = False
