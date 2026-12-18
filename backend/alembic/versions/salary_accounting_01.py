"""Add auditable payroll claims and salary cost allocations."""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "salary_accounting_01"
down_revision = "vehicle_links_01"
branch_labels = depends_on = None


def upgrade():
    op.create_table(
        "salary_payment_claims",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "salary_record_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("salary_records.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "bank_ledger_entry_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("bank_ledger_entries.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("amount", sa.Numeric(14, 2), nullable=False),
        sa.Column("source_snapshot", postgresql.JSONB(), nullable=False),
        sa.Column("request_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "created_by",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
        ),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.Column("is_voided", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("voided_at", sa.DateTime()),
        sa.Column(
            "voided_by",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
        ),
        sa.Column("void_reason", sa.Text()),
        sa.Column("void_request_id", postgresql.UUID(as_uuid=True)),
        sa.CheckConstraint("amount > 0", name="ck_salary_payment_claim_amount"),
        sa.CheckConstraint(
            "NOT is_voided OR (voided_at IS NOT NULL AND voided_by IS NOT NULL "
            "AND void_reason IS NOT NULL AND void_request_id IS NOT NULL)",
            name="ck_salary_payment_claim_void_audit",
        ),
        sa.UniqueConstraint("request_id", name="uq_salary_payment_claim_request"),
        sa.UniqueConstraint("void_request_id", name="uq_salary_payment_claim_void_request"),
    )
    op.create_index(
        "uq_salary_payment_claim_active_source",
        "salary_payment_claims",
        ["salary_record_id", "bank_ledger_entry_id"],
        unique=True,
        postgresql_where=sa.text("is_voided = false"),
    )
    op.create_index(
        "ix_salary_payment_claims_bank_entry_active",
        "salary_payment_claims",
        ["bank_ledger_entry_id"],
        postgresql_where=sa.text("is_voided = false"),
    )

    op.create_table(
        "salary_cost_allocation_batches",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "salary_record_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("salary_records.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("component_snapshot", postgresql.JSONB(), nullable=False),
        sa.Column(
            "created_by",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
        ),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("version > 0", name="ck_salary_cost_allocation_batch_version"),
        sa.UniqueConstraint(
            "salary_record_id", "version", name="uq_salary_cost_allocation_batch_version"
        ),
    )
    op.create_index(
        "ix_salary_cost_allocation_batches_salary",
        "salary_cost_allocation_batches",
        ["salary_record_id", "version"],
    )

    op.create_table(
        "salary_cost_allocations",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column(
            "batch_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("salary_cost_allocation_batches.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "salary_record_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("salary_records.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("component_key", sa.String(32), nullable=False),
        sa.Column("cost_month", sa.String(7), nullable=False),
        sa.Column("target_type", sa.String(16), nullable=False),
        sa.Column("vehicle_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("vehicles.id", ondelete="RESTRICT")),
        sa.Column(
            "aerial_vehicle_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("aerial_vehicles.id", ondelete="RESTRICT"),
        ),
        sa.Column("department", sa.String(128)),
        sa.Column("target_name", sa.String(255), nullable=False),
        sa.Column("allocation_method", sa.String(16), nullable=False),
        sa.Column("weight", sa.Numeric(14, 4)),
        sa.Column("amount", sa.Numeric(14, 2), nullable=False),
        sa.Column("position", sa.Integer(), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.CheckConstraint("amount > 0", name="ck_salary_cost_allocation_amount"),
        sa.CheckConstraint(
            "(target_type = 'vehicle' AND vehicle_id IS NOT NULL AND aerial_vehicle_id IS NULL AND department IS NULL) "
            "OR (target_type = 'aerial' AND aerial_vehicle_id IS NOT NULL AND vehicle_id IS NULL AND department IS NULL) "
            "OR (target_type = 'department' AND department IS NOT NULL AND vehicle_id IS NULL AND aerial_vehicle_id IS NULL)",
            name="ck_salary_cost_allocation_target",
        ),
        sa.CheckConstraint(
            "allocation_method IN ('percentage', 'hours', 'fixed', 'manual')",
            name="ck_salary_cost_allocation_method",
        ),
        sa.UniqueConstraint("batch_id", "position", name="uq_salary_cost_allocation_position"),
    )
    op.create_index(
        "ix_salary_cost_allocations_salary_month",
        "salary_cost_allocations",
        ["salary_record_id", "cost_month"],
    )
    op.create_index(
        "ix_salary_cost_allocations_vehicle_month",
        "salary_cost_allocations",
        ["vehicle_id", "cost_month"],
    )
    op.create_index(
        "ix_salary_cost_allocations_aerial_month",
        "salary_cost_allocations",
        ["aerial_vehicle_id", "cost_month"],
    )


def downgrade():
    bind = op.get_bind()
    for table in (
        "salary_payment_claims",
        "salary_cost_allocations",
        "salary_cost_allocation_batches",
    ):
        if bind.scalar(sa.text(f"SELECT EXISTS (SELECT 1 FROM {table})")):
            raise RuntimeError(f"保留工资审计数据，禁止降级删除 {table}")
    op.drop_table("salary_cost_allocations")
    op.drop_table("salary_cost_allocation_batches")
    op.drop_table("salary_payment_claims")
