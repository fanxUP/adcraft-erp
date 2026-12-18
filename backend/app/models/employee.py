import uuid
from datetime import date, datetime
from sqlalchemy import CheckConstraint, Boolean, Date, DateTime, Index, Numeric, String, Text, ForeignKey, text
from sqlalchemy.dialects.postgresql import UUID, JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship
from app.models.base import Base, TimestampMixin, SoftDeleteMixin

class Employee(Base, TimestampMixin, SoftDeleteMixin):
    __tablename__ = "employees"
    __table_args__ = (
        Index(
            "uq_employees_user_id_not_deleted",
            "user_id",
            unique=True,
            postgresql_where=text("user_id IS NOT NULL AND deleted_at IS NULL"),
        ),
        {"comment": "员工档案"},
    )
    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=uuid.uuid4)
    employee_no: Mapped[str] = mapped_column(String(32), unique=True, nullable=False)
    name: Mapped[str] = mapped_column(String(64), nullable=False)
    phone: Mapped[str | None] = mapped_column(String(32), nullable=True)
    gender: Mapped[str | None] = mapped_column(String(8), nullable=True)
    ethnicity: Mapped[str | None] = mapped_column(String(32), nullable=True)
    birth_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    department: Mapped[str | None] = mapped_column(String(32), nullable=True)
    position: Mapped[str | None] = mapped_column(String(64), nullable=True)
    employment_type: Mapped[str | None] = mapped_column(String(16), nullable=True)
    hire_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    resignation_date: Mapped[date | None] = mapped_column(Date, nullable=True)
    employment_status: Mapped[str] = mapped_column(String(16), default="active")
    id_card: Mapped[str | None] = mapped_column(String(32), nullable=True)
    license_no: Mapped[str | None] = mapped_column(String(64), nullable=True, comment="驾驶证号")
    license_type: Mapped[str | None] = mapped_column(String(32), nullable=True, comment="驾驶证类型")
    license_expire_date: Mapped[datetime | None] = mapped_column(DateTime, nullable=True, comment="驾驶证到期日")
    id_card_front_url: Mapped[str | None] = mapped_column(String(500), nullable=True, comment="身份证正面照片")
    id_card_back_url: Mapped[str | None] = mapped_column(String(500), nullable=True, comment="身份证反面照片")
    education: Mapped[str | None] = mapped_column(String(32), nullable=True)
    emergency_contact: Mapped[str | None] = mapped_column(String(64), nullable=True)
    emergency_phone: Mapped[str | None] = mapped_column(String(32), nullable=True)
    skills: Mapped[dict | None] = mapped_column(JSONB, nullable=True)
    bank_name: Mapped[str | None] = mapped_column(String(128), nullable=True)
    bank_account: Mapped[str | None] = mapped_column(String(64), nullable=True)
    address: Mapped[str | None] = mapped_column(String, nullable=True)
    user_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=True)
    user = relationship("User", foreign_keys=[user_id], lazy="joined")
    remark: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)


class VehicleAssignment(Base, TimestampMixin):
    __tablename__ = "employee_vehicle_assignments"
    __table_args__ = (
        CheckConstraint("num_nonnulls(vehicle_id,aerial_vehicle_id)=1", name="ck_assignment_target"),
        CheckConstraint("end_date IS NULL OR end_date >= start_date", name="ck_assignment_period"),
        Index("ix_assignment_employee_period", "employee_id", "start_date", "end_date"),
    )
    id: Mapped[uuid.UUID] = mapped_column(primary_key=True, default=uuid.uuid4)
    employee_id: Mapped[uuid.UUID] = mapped_column(ForeignKey("employees.id"))
    vehicle_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("vehicles.id"), index=True)
    aerial_vehicle_id: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("aerial_vehicles.id"), index=True)
    role: Mapped[str] = mapped_column(String(32))
    start_date: Mapped[date]
    end_date: Mapped[date | None]
    is_default: Mapped[bool] = mapped_column(default=False)
    version: Mapped[int] = mapped_column(default=1)
    created_by: Mapped[uuid.UUID | None] = mapped_column(ForeignKey("users.id"))
    cancelled_at: Mapped[datetime | None]
    cancellation_reason: Mapped[str | None] = mapped_column(String(128))
    cancelled: Mapped[bool] = mapped_column(default=False)
