"""Align the employee table comment with ORM metadata."""

from alembic import op


revision = "employee_comment_01"
down_revision = "receivables_bank_01"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table_comment("employees", "员工档案")


def downgrade() -> None:
    op.drop_table_comment("employees", existing_comment="员工档案")
