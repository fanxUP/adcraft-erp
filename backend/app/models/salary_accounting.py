"""Auditable links between payroll, existing cash movements, and cost targets."""

import uuid
from datetime import datetime
from decimal import Decimal

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base


class SalaryPaymentClaim(Base):
    """A claim against an already recorded manual bank expense."""

    __tablename__ = "salary_payment_claims"
    __table_args__ = (
        CheckConstraint("amount > 0", name="ck_salary_payment_claim_amount"),
        CheckConstraint(
            "NOT is_voided OR (voided_at IS NOT NULL AND voided_by IS NOT NULL "
            "AND void_reason IS NOT NULL AND void_request_id IS NOT NULL)",
            name="ck_salary_payment_claim_void_audit",
        ),
        Index(
            "uq_salary_payment_claim_active_source",
            "salary_record_id",
            "bank_ledger_entry_id",
            unique=True,
            postgresql_where=text("is_voided = false"),
        ),
        Index(
            "ix_salary_payment_claims_bank_entry_active",
            "bank_ledger_entry_id",
            postgresql_where=text("is_voided = false"),
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    salary_record_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("salary_records.id", ondelete="RESTRICT"), nullable=False
    )
    bank_ledger_entry_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("bank_ledger_entries.id", ondelete="RESTRICT"), nullable=False
    )
    amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    source_snapshot: Mapped[dict] = mapped_column(JSONB, nullable=False)
    request_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False, unique=True)
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), nullable=False)
    is_voided: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False, server_default=text("false"))
    voided_at: Mapped[DateTime | None] = mapped_column(DateTime, nullable=True)
    voided_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    void_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    void_request_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True, unique=True)


class SalaryCostAllocationBatch(Base):
    """Immutable version header. Empty batches intentionally clear active allocation."""

    __tablename__ = "salary_cost_allocation_batches"
    __table_args__ = (
        CheckConstraint("version > 0", name="ck_salary_cost_allocation_batch_version"),
        UniqueConstraint("salary_record_id", "version", name="uq_salary_cost_allocation_batch_version"),
        Index("ix_salary_cost_allocation_batches_salary", "salary_record_id", "version"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    salary_record_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("salary_records.id", ondelete="RESTRICT"), nullable=False
    )
    version: Mapped[int] = mapped_column(Integer, nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    component_snapshot: Mapped[dict] = mapped_column(JSONB, nullable=False)
    created_by: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), nullable=False)


class SalaryCostAllocation(Base):
    """One component of one salary allocated to a vehicle or department."""

    __tablename__ = "salary_cost_allocations"
    __table_args__ = (
        CheckConstraint("amount > 0", name="ck_salary_cost_allocation_amount"),
        CheckConstraint(
            "(target_type = 'vehicle' AND vehicle_id IS NOT NULL AND aerial_vehicle_id IS NULL AND department IS NULL) "
            "OR (target_type = 'aerial' AND aerial_vehicle_id IS NOT NULL AND vehicle_id IS NULL AND department IS NULL) "
            "OR (target_type = 'department' AND department IS NOT NULL AND vehicle_id IS NULL AND aerial_vehicle_id IS NULL)",
            name="ck_salary_cost_allocation_target",
        ),
        CheckConstraint(
            "allocation_method IN ('percentage', 'hours', 'fixed', 'manual')",
            name="ck_salary_cost_allocation_method",
        ),
        UniqueConstraint("batch_id", "position", name="uq_salary_cost_allocation_position"),
        Index("ix_salary_cost_allocations_salary_month", "salary_record_id", "cost_month"),
        Index("ix_salary_cost_allocations_vehicle_month", "vehicle_id", "cost_month"),
        Index("ix_salary_cost_allocations_aerial_month", "aerial_vehicle_id", "cost_month"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    batch_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("salary_cost_allocation_batches.id", ondelete="RESTRICT"), nullable=False
    )
    salary_record_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("salary_records.id", ondelete="RESTRICT"), nullable=False
    )
    component_key: Mapped[str] = mapped_column(String(32), nullable=False)
    cost_month: Mapped[str] = mapped_column(String(7), nullable=False)
    target_type: Mapped[str] = mapped_column(String(16), nullable=False)
    vehicle_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("vehicles.id", ondelete="RESTRICT"), nullable=True
    )
    aerial_vehicle_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("aerial_vehicles.id", ondelete="RESTRICT"), nullable=True
    )
    department: Mapped[str | None] = mapped_column(String(128), nullable=True)
    target_name: Mapped[str] = mapped_column(String(255), nullable=False)
    allocation_method: Mapped[str] = mapped_column(String(16), nullable=False)
    weight: Mapped[Decimal | None] = mapped_column(Numeric(14, 4), nullable=True)
    amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), nullable=False)
    position: Mapped[int] = mapped_column(Integer, nullable=False)
    reason: Mapped[str] = mapped_column(Text, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime, server_default=func.now(), nullable=False)
