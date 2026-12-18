"""Add normalized aerial participants and reviewable attendance evidence."""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "p6_business_sources_01"
down_revision = "salary_accounting_01"
branch_labels = depends_on = None


def upgrade():
    op.create_table(
        "aerial_ledger_participants",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("ledger_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("aerial_daily_ledgers.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("personnel_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("aerial_personnel.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("role", sa.String(16), nullable=False),
        sa.Column("work_start_time", sa.DateTime()),
        sa.Column("work_end_time", sa.DateTime()),
        sa.Column("allowance_basis", postgresql.JSONB()),
        sa.Column("is_active", sa.Boolean(), server_default=sa.text("true"), nullable=False),
        sa.Column("created_by", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="SET NULL")),
        sa.Column("updated_by", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="SET NULL")),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("role IN ('operator', 'driver', 'assistant', 'technician')", name="ck_aerial_ledger_participant_role"),
        sa.CheckConstraint("work_end_time IS NULL OR work_start_time IS NULL OR work_end_time >= work_start_time", name="ck_aerial_ledger_participant_time"),
    )
    op.create_index(
        "uq_aerial_ledger_participant_active_role",
        "aerial_ledger_participants",
        ["ledger_id", "personnel_id", "role"],
        unique=True,
        postgresql_where=sa.text("is_active = true"),
    )
    op.create_index(
        "ix_aerial_ledger_participants_personnel",
        "aerial_ledger_participants",
        ["personnel_id", "ledger_id"],
    )

    op.create_table(
        "attendance_business_sources",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("employee_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("employees.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("business_date", sa.Date(), nullable=False),
        sa.Column("source_type", sa.String(24), nullable=False),
        sa.Column("source_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("attendance_record_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("attendance_records.id", ondelete="SET NULL")),
        sa.Column("source_snapshot", postgresql.JSONB(), nullable=False),
        sa.Column("status", sa.String(16), nullable=False),
        sa.Column("decision_reason", sa.Text()),
        sa.Column("reviewed_by", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="SET NULL")),
        sa.Column("reviewed_at", sa.DateTime()),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("source_type IN ('aerial_participant', 'aerial_ledger_primary', 'vehicle_trip', 'vehicle_dispatch')", name="ck_attendance_business_source_type"),
        sa.CheckConstraint("status IN ('confirmed', 'rejected')", name="ck_attendance_business_source_status"),
        sa.CheckConstraint("status <> 'rejected' OR coalesce(length(trim(decision_reason)), 0) > 0", name="ck_attendance_business_source_rejection_reason"),
        sa.UniqueConstraint("source_type", "source_id", name="uq_attendance_business_source_ref"),
    )
    op.create_index(
        "ix_attendance_business_source_employee_day",
        "attendance_business_sources",
        ["employee_id", "business_date"],
    )

    op.add_column(
        "aerial_ledger_settlements",
        sa.Column("is_voided", sa.Boolean(), server_default=sa.text("false"), nullable=False),
    )
    op.add_column("aerial_ledger_settlements", sa.Column("reversed_at", sa.DateTime()))
    op.add_column(
        "aerial_ledger_settlements",
        sa.Column("reversed_by", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="SET NULL")),
    )
    op.add_column("aerial_ledger_settlements", sa.Column("reversal_reason", sa.Text()))
    op.create_table(
        "aerial_receipt_matches",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("request_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("bank_entry_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("bank_ledger_entries.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("ledger_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("aerial_daily_ledgers.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("settlement_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("aerial_ledger_settlements.id", ondelete="RESTRICT"), nullable=False),
        sa.Column("amount", sa.Numeric(12, 2), nullable=False),
        sa.Column("mode", sa.String(24), nullable=False),
        sa.Column("status", sa.String(16), server_default="active", nullable=False),
        sa.Column("source_snapshot", postgresql.JSONB(), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("created_by", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="SET NULL")),
        sa.Column("reversed_at", sa.DateTime()),
        sa.Column("reversed_by", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="SET NULL")),
        sa.Column("reversal_reason", sa.Text()),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("request_id", "ledger_id", name="uq_aerial_receipt_match_request_ledger"),
        sa.CheckConstraint("amount > 0", name="ck_aerial_receipt_match_amount_positive"),
        sa.CheckConstraint("mode IN ('created_settlement', 'linked_settlement')", name="ck_aerial_receipt_match_mode"),
        sa.CheckConstraint("status IN ('active', 'reversed')", name="ck_aerial_receipt_match_status"),
        sa.CheckConstraint("status <> 'reversed' OR coalesce(length(trim(reversal_reason)), 0) > 0", name="ck_aerial_receipt_match_reversal_reason"),
    )
    op.create_index("ix_aerial_receipt_match_bank_active", "aerial_receipt_matches", ["bank_entry_id", "status"])
    op.create_index("ix_aerial_receipt_match_settlement_active", "aerial_receipt_matches", ["settlement_id", "status"])
    op.create_index("ix_aerial_receipt_match_ledger_active", "aerial_receipt_matches", ["ledger_id", "status"])


def downgrade():
    bind = op.get_bind()
    for table in ("aerial_receipt_matches", "attendance_business_sources", "aerial_ledger_participants"):
        if bind.scalar(sa.text(f"SELECT EXISTS (SELECT 1 FROM {table})")):
            raise RuntimeError(f"保留作业人员与考勤依据审计数据，禁止降级删除 {table}")
    if bind.scalar(sa.text("SELECT EXISTS (SELECT 1 FROM aerial_ledger_settlements WHERE is_voided)")):
        raise RuntimeError("保留已冲回的结算审计信息，禁止降级删除 aerial_ledger_settlements.is_voided")
    op.drop_index("ix_aerial_receipt_match_ledger_active", table_name="aerial_receipt_matches")
    op.drop_index("ix_aerial_receipt_match_settlement_active", table_name="aerial_receipt_matches")
    op.drop_index("ix_aerial_receipt_match_bank_active", table_name="aerial_receipt_matches")
    op.drop_table("aerial_receipt_matches")
    op.drop_column("aerial_ledger_settlements", "reversal_reason")
    op.drop_column("aerial_ledger_settlements", "reversed_by")
    op.drop_column("aerial_ledger_settlements", "reversed_at")
    op.drop_column("aerial_ledger_settlements", "is_voided")
    op.drop_table("attendance_business_sources")
    op.drop_table("aerial_ledger_participants")
