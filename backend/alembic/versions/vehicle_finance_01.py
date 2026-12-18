"""P3: ownership metadata only. No ledger backfill."""

import sqlalchemy as sa

from alembic import op

revision = "vehicle_finance_01"
down_revision = "vehicle_people_01"
branch_labels = depends_on = None


def upgrade():
    op.add_column(
        "finance_categories",
        sa.Column(
            "vehicle_scope", sa.String(10), nullable=False, server_default="none"
        ),
    )
    op.add_column(
        "finance_categories",
        sa.Column(
            "vehicle_required", sa.Boolean, nullable=False, server_default="false"
        ),
    )
    op.execute(
        """UPDATE finance_categories SET vehicle_required=true, vehicle_scope=CASE WHEN code='finance_category_003' THEN 'aerial' ELSE 'both' END WHERE code IN ('finance_category_003','finance_category_009','bank_ledger_06_vehicle_insurance')"""
    )
    # Employee wages and labour may carry a vehicle but never require one.
    op.execute("UPDATE finance_categories SET vehicle_scope='both' WHERE code IN ('finance_category_005','finance_category_025')")
    for table in ("expenses", "bank_ledger_entries"):
        op.add_column(table, sa.Column("pending_reason", sa.String(255)))
    op.execute("""CREATE TABLE finance_vehicle_allocations (
	id UUID NOT NULL,
	entry_id UUID,
	expense_id UUID,
	cost_id UUID,
	payment_id UUID,
	payable_id UUID,
	vehicle_id UUID,
	aerial_id UUID,
	plate TEXT NOT NULL,
	name TEXT,
	amount NUMERIC(14, 2) NOT NULL CHECK (amount>0),
	nature VARCHAR(32) NOT NULL,
	month VARCHAR(7),
	reason TEXT,
	insurance TEXT,
	policy_start DATE,
	policy_end DATE,
	refund_of UUID,
	PRIMARY KEY (id),
	CHECK (num_nonnulls(entry_id,expense_id,cost_id,payment_id,payable_id)=1),
	CHECK (num_nonnulls(vehicle_id,aerial_id)=1),
	UNIQUE (entry_id),
	UNIQUE (expense_id),
	UNIQUE (cost_id),
	UNIQUE (payment_id),
	UNIQUE (payable_id),
	FOREIGN KEY(entry_id) REFERENCES bank_ledger_entries (id) ON DELETE CASCADE,
	FOREIGN KEY(expense_id) REFERENCES expenses (id) ON DELETE CASCADE,
	FOREIGN KEY(cost_id) REFERENCES project_costs (id) ON DELETE CASCADE,
	FOREIGN KEY(payment_id) REFERENCES payments (id) ON DELETE CASCADE,
	FOREIGN KEY(payable_id) REFERENCES payable_payments (id) ON DELETE CASCADE,
	FOREIGN KEY(vehicle_id) REFERENCES vehicles (id),
	FOREIGN KEY(aerial_id) REFERENCES aerial_vehicles (id),
	FOREIGN KEY(refund_of) REFERENCES bank_ledger_entries (id) ON DELETE RESTRICT
)""")
    op.execute(
        """CREATE INDEX ix_finance_vehicle_allocations_vehicle_id ON finance_vehicle_allocations (vehicle_id)"""
    )
    op.execute(
        """CREATE INDEX ix_finance_vehicle_allocations_aerial_id ON finance_vehicle_allocations (aerial_id)"""
    )
    op.execute("""CREATE TABLE finance_personnel_links (
	id UUID NOT NULL,
	entry_id UUID,
	expense_id UUID,
	cost_id UUID,
	payment_id UUID,
	payable_id UUID,
	employee_id UUID,
	external_id UUID,
	driver_id UUID,
	role VARCHAR(16) NOT NULL,
	name TEXT NOT NULL,
	PRIMARY KEY (id),
	CHECK (num_nonnulls(entry_id,expense_id,cost_id,payment_id,payable_id)=1),
	CHECK (num_nonnulls(employee_id,external_id,driver_id)=1),
	FOREIGN KEY(entry_id) REFERENCES bank_ledger_entries (id) ON DELETE CASCADE,
	FOREIGN KEY(expense_id) REFERENCES expenses (id) ON DELETE CASCADE,
	FOREIGN KEY(cost_id) REFERENCES project_costs (id) ON DELETE CASCADE,
	FOREIGN KEY(payment_id) REFERENCES payments (id) ON DELETE CASCADE,
	FOREIGN KEY(payable_id) REFERENCES payable_payments (id) ON DELETE CASCADE,
	FOREIGN KEY(employee_id) REFERENCES employees (id),
	FOREIGN KEY(external_id) REFERENCES aerial_personnel (id),
	FOREIGN KEY(driver_id) REFERENCES vehicle_drivers (id)
)""")
    op.execute(
        """CREATE INDEX ix_finance_personnel_links_employee_id ON finance_personnel_links (employee_id)"""
    )


def downgrade():
    for table in (
        "finance_personnel_links",
        "finance_vehicle_allocations",
        "expenses",
        "bank_ledger_entries",
    ):
        condition = (
            "" if table.startswith("finance_") else " WHERE pending_reason IS NOT NULL"
        )
        if op.get_bind().scalar(
            sa.text("SELECT EXISTS(SELECT FROM " + table + condition + ")")
        ):
            raise RuntimeError("存在财务归属，禁止直接回退")
    for table in ("finance_personnel_links", "finance_vehicle_allocations"):
        op.drop_table(table)
    for table in ("expenses", "bank_ledger_entries"):
        op.drop_column(table, "pending_reason")
    for col in ("vehicle_scope", "vehicle_required"):
        op.drop_column("finance_categories", col)
