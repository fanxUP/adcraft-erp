import uuid
from decimal import Decimal
from datetime import date, datetime, time
from sqlalchemy import Boolean, CheckConstraint, Date, DateTime, Index, Integer, Numeric, String, Text, Time, ForeignKey, UniqueConstraint
from sqlalchemy.dialects.postgresql import UUID, JSONB
from sqlalchemy.orm import Mapped, mapped_column
from app.models.base import Base, TimestampMixin

class AttendanceRule(Base, TimestampMixin):
    __tablename__ = "attendance_rules"
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    name: Mapped[str] = mapped_column(String(64), nullable=False)
    department: Mapped[str | None] = mapped_column(String(32), nullable=True)
    check_in_time: Mapped[time] = mapped_column(Time, nullable=False)
    check_out_time: Mapped[time] = mapped_column(Time, nullable=False)
    work_days: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    late_threshold: Mapped[int] = mapped_column(Integer, default=0)
    early_leave_threshold: Mapped[int] = mapped_column(Integer, default=0)
    overtime_rate: Mapped[Decimal | None] = mapped_column(Numeric(3, 1), default=1.5)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)

class AttendanceRecord(Base, TimestampMixin):
    __tablename__ = "attendance_records"
    __table_args__ = (UniqueConstraint("employee_id", "date", name="uq_attendance_employee_date"),)
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    employee_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("employees.id"), nullable=False)
    date: Mapped[date] = mapped_column(Date, nullable=False)
    check_in_time: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    check_out_time: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    check_in_status: Mapped[str] = mapped_column(String(16), default="normal")
    check_out_status: Mapped[str] = mapped_column(String(16), default="normal")
    source: Mapped[str] = mapped_column(String(16), default="manual")
    remark: Mapped[str | None] = mapped_column(Text, nullable=True)
    overtime_hours: Mapped[Decimal | None] = mapped_column(Numeric(5, 1), nullable=True, default=0)


class AttendanceBusinessSource(Base, TimestampMixin):
    """Human-reviewed evidence behind a workday attendance record."""

    __tablename__ = "attendance_business_sources"
    __table_args__ = (
        UniqueConstraint("source_type", "source_id", name="uq_attendance_business_source_ref"),
        Index("ix_attendance_business_source_employee_day", "employee_id", "business_date"),
        CheckConstraint(
            "source_type IN ('aerial_participant', 'aerial_ledger_primary', 'vehicle_trip', 'vehicle_dispatch')",
            name="ck_attendance_business_source_type",
        ),
        CheckConstraint("status IN ('confirmed', 'rejected')", name="ck_attendance_business_source_status"),
        CheckConstraint(
            "status <> 'rejected' OR coalesce(length(trim(decision_reason)), 0) > 0",
            name="ck_attendance_business_source_rejection_reason",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    employee_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), ForeignKey("employees.id", ondelete="RESTRICT"), nullable=False)
    business_date: Mapped[date] = mapped_column(Date, nullable=False)
    source_type: Mapped[str] = mapped_column(String(24), nullable=False)
    source_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    attendance_record_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("attendance_records.id", ondelete="SET NULL"), nullable=True)
    source_snapshot: Mapped[dict] = mapped_column(JSONB, nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    decision_reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    reviewed_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True)
    reviewed_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
