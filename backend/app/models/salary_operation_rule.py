"""Reviewed operational salary-rule drafts; these never alter payroll totals."""

import uuid
from datetime import date, datetime
from decimal import Decimal

from sqlalchemy import Boolean, CheckConstraint, Date, DateTime, ForeignKey, Index, Numeric, String, Text, UniqueConstraint, func, text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class SalaryOperationRule(Base):
    __tablename__ = "salary_operation_rules"
    __table_args__ = (
        CheckConstraint("rule_type IN ('aerial_allowance', 'commission', 'dispatch_allowance')", name="ck_salary_operation_rule_type"),
        CheckConstraint("calculation_method IN ('fixed', 'per_trip', 'percentage')", name="ck_salary_operation_rule_method"),
        CheckConstraint("review_status IN ('draft', 'pending_review', 'approved', 'rejected')", name="ck_salary_operation_rule_review_status"),
        CheckConstraint("amount >= 0 AND (rate IS NULL OR rate BETWEEN 0 AND 100) AND (monthly_cap IS NULL OR monthly_cap >= 0)", name="ck_salary_operation_rule_amounts"),
        CheckConstraint("effective_to IS NULL OR effective_to >= effective_from", name="ck_salary_operation_rule_period"),
        UniqueConstraint("rule_type", "effective_from", name="uq_salary_operation_rule_type_date"),
        Index("ix_salary_operation_rules_status_date", "review_status", "effective_from"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    rule_type: Mapped[str] = mapped_column(String(32), nullable=False)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    calculation_method: Mapped[str] = mapped_column(String(16), nullable=False)
    amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False, default=0, server_default=text("0"))
    rate: Mapped[Decimal | None] = mapped_column(Numeric(8, 4), nullable=True)
    monthly_cap: Mapped[Decimal | None] = mapped_column(Numeric(14, 2), nullable=True)
    effective_from: Mapped[date] = mapped_column(Date, nullable=False)
    effective_to: Mapped[date | None] = mapped_column(Date, nullable=True)
    is_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=text("false"))
    review_status: Mapped[str] = mapped_column(String(24), nullable=False, default="draft", server_default="draft")
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    review_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), nullable=False)
    reviewed_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
