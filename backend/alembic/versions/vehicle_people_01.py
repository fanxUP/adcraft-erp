"""P2. Preserve vehicle_drivers.employee_id (users FK) without backfill."""

import sqlalchemy as sa
from alembic import op

revision = "vehicle_people_01"
down_revision = "employee_comment_01"
branch_labels = depends_on = None
links = [("vehicle_drivers", "hr_employee_id"), ("aerial_personnel", "employee_id")]


def upgrade():
    for table, col in links:
        op.add_column(table, sa.Column(col, sa.UUID(), sa.ForeignKey("employees.id")))
        op.create_index(
            "uq_" + table + "_staff",
            table,
            [col],
            unique=True,
            postgresql_where=sa.text("deleted_at IS NULL"),
        )
    table = "employee_vehicle_assignments"
    op.create_table(
        table,
        sa.Column("id", sa.UUID(), primary_key=True),
        sa.Column(
            "employee_id", sa.UUID(), sa.ForeignKey("employees.id"), nullable=False
        ),
        sa.Column("vehicle_id", sa.UUID(), sa.ForeignKey("vehicles.id"), index=True),
        sa.Column(
            "aerial_vehicle_id",
            sa.UUID(),
            sa.ForeignKey("aerial_vehicles.id"),
            index=True,
        ),
        sa.Column("role", sa.String(32), nullable=False),
        sa.Column("start_date", sa.Date(), nullable=False),
        sa.Column("end_date", sa.Date()),
        sa.Column("is_default", sa.Boolean(), nullable=False),
        sa.Column("version", sa.Integer(), nullable=False),
        sa.Column("created_by", sa.UUID(), sa.ForeignKey("users.id")),
        sa.Column("cancelled_at", sa.DateTime()),
        sa.Column("cancellation_reason", sa.String(128)),
        sa.Column("cancelled", sa.Boolean(), nullable=False),
        *(
            sa.Column(k, sa.DateTime(), nullable=False, server_default=sa.func.now())
            for k in ("created_at", "updated_at")
        ),
        sa.CheckConstraint(
            "num_nonnulls(vehicle_id,aerial_vehicle_id)=1", name="ck_assignment_target"
        ),
        sa.CheckConstraint(
            "end_date IS NULL OR end_date >= start_date", name="ck_assignment_period"
        ),
    )
    op.create_index(
        "ix_assignment_employee_period",
        table,
        ["employee_id", "start_date", "end_date"],
    )


def downgrade():
    # A downgrade is safe only before P2 has been used.
    if op.get_bind().scalar(
        sa.text("""
        SELECT EXISTS (SELECT FROM employee_vehicle_assignments)
            OR EXISTS (SELECT FROM aerial_personnel WHERE employee_id IS NOT NULL)
            OR EXISTS (SELECT FROM vehicle_drivers WHERE hr_employee_id IS NOT NULL)
    """)
    ):
        raise RuntimeError("已有任职或人员关联，禁止直接降级删除，请使用已验证备份恢复")
    op.drop_table("employee_vehicle_assignments")
    for table, col in links:
        op.drop_index("uq_" + table + "_staff", table_name=table)
        op.drop_column(table, col)
