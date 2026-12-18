"""Store reviewed, disabled operational salary-rule drafts."""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "salary_operation_rules_01"
down_revision = "p6_business_sources_01"
branch_labels = depends_on = None


def upgrade():
    op.create_table(
        "salary_operation_rules",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("rule_type", sa.String(32), nullable=False),
        sa.Column("name", sa.String(128), nullable=False),
        sa.Column("calculation_method", sa.String(16), nullable=False),
        sa.Column("amount", sa.Numeric(14, 2), server_default="0", nullable=False),
        sa.Column("rate", sa.Numeric(8, 4)),
        sa.Column("monthly_cap", sa.Numeric(14, 2)),
        sa.Column("effective_from", sa.Date(), nullable=False),
        sa.Column("effective_to", sa.Date()),
        sa.Column("is_enabled", sa.Boolean(), server_default=sa.text("false"), nullable=False),
        sa.Column("review_status", sa.String(24), server_default="draft", nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column("review_reason", sa.Text()),
        sa.Column("created_by", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="SET NULL")),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.Column("reviewed_by", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="SET NULL")),
        sa.Column("reviewed_at", sa.DateTime()),
        sa.CheckConstraint("rule_type IN ('aerial_allowance', 'commission', 'dispatch_allowance')", name="ck_salary_operation_rule_type"),
        sa.CheckConstraint("calculation_method IN ('fixed', 'per_trip', 'percentage')", name="ck_salary_operation_rule_method"),
        sa.CheckConstraint("review_status IN ('draft', 'pending_review', 'approved', 'rejected')", name="ck_salary_operation_rule_review_status"),
        sa.CheckConstraint("amount >= 0 AND (rate IS NULL OR rate BETWEEN 0 AND 100) AND (monthly_cap IS NULL OR monthly_cap >= 0)", name="ck_salary_operation_rule_amounts"),
        sa.CheckConstraint("effective_to IS NULL OR effective_to >= effective_from", name="ck_salary_operation_rule_period"),
        sa.UniqueConstraint("rule_type", "effective_from", name="uq_salary_operation_rule_type_date"),
    )
    op.create_index("ix_salary_operation_rules_status_date", "salary_operation_rules", ["review_status", "effective_from"])


def downgrade():
    if op.get_bind().scalar(sa.text("SELECT EXISTS(SELECT 1 FROM salary_operation_rules)")):
        raise RuntimeError("工资作业规则存在复核记录，禁止直接回退")
    op.drop_index("ix_salary_operation_rules_status_date", table_name="salary_operation_rules")
    op.drop_table("salary_operation_rules")
