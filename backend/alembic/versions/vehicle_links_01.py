"""P4. Empty match journal and monthly breakdown."""

import sqlalchemy as sa

from alembic import op

revision = "vehicle_links_01"
down_revision = "vehicle_finance_01"
branch_labels = depends_on = None


def upgrade():
    op.execute("""CREATE TABLE vehicle_finance_links (
	id UUID NOT NULL,
	allocation_id UUID,
	fuel_id UUID,
	maintenance_id UUID,
	certificate_id UUID,
	incident_id UUID,
	aerial_id UUID,
	advance_id UUID,
	snapshot JSON NOT NULL,
	amount NUMERIC(14, 2) NOT NULL CHECK (amount>0),
	direction TEXT NOT NULL CHECK (direction='expense'),
	status TEXT NOT NULL,
	version INTEGER NOT NULL,
	created_by UUID NOT NULL,
	created_at TIMESTAMP WITH TIME ZONE DEFAULT now() NOT NULL,
	reason TEXT NOT NULL,
	void_by UUID,
	void_at TIMESTAMP WITH TIME ZONE,
	void_reason TEXT,
	request_id UUID NOT NULL,
	void_request_id UUID,
	PRIMARY KEY (id),
	CHECK ((status='active' and version=1 and allocation_id is not null and
 num_nonnulls(fuel_id,maintenance_id,certificate_id,incident_id,aerial_id,advance_id)=1)
 or (status='void' and version=2 and void_request_id is not null and void_by is not null and void_reason is not null)),
	FOREIGN KEY(allocation_id) REFERENCES finance_vehicle_allocations (id),
	FOREIGN KEY(fuel_id) REFERENCES vehicle_fuel_records (id),
	FOREIGN KEY(maintenance_id) REFERENCES vehicle_maintenance_records (id),
	FOREIGN KEY(certificate_id) REFERENCES vehicle_certificates (id),
	FOREIGN KEY(incident_id) REFERENCES vehicle_incidents (id),
	FOREIGN KEY(aerial_id) REFERENCES aerial_vehicle_costs (id),
	FOREIGN KEY(advance_id) REFERENCES aerial_personnel_expenses (id),
	UNIQUE (request_id),
	UNIQUE (void_request_id)
)""")
    op.execute(
        """CREATE INDEX ix_vehicle_finance_links_advance_id ON vehicle_finance_links (advance_id)"""
    )
    op.execute(
        """CREATE INDEX ix_vehicle_finance_links_aerial_id ON vehicle_finance_links (aerial_id)"""
    )
    op.execute(
        """CREATE INDEX ix_vehicle_finance_links_allocation_id ON vehicle_finance_links (allocation_id)"""
    )
    op.execute(
        """CREATE INDEX ix_vehicle_finance_links_certificate_id ON vehicle_finance_links (certificate_id)"""
    )
    op.execute(
        """CREATE INDEX ix_vehicle_finance_links_fuel_id ON vehicle_finance_links (fuel_id)"""
    )
    op.execute(
        """CREATE INDEX ix_vehicle_finance_links_incident_id ON vehicle_finance_links (incident_id)"""
    )
    op.execute(
        """CREATE INDEX ix_vehicle_finance_links_maintenance_id ON vehicle_finance_links (maintenance_id)"""
    )
    op.execute("""CREATE TABLE vehicle_cost_period_allocations (
	id UUID NOT NULL,
	link_id UUID NOT NULL,
	month DATE NOT NULL,
	amount NUMERIC(14, 2) NOT NULL CHECK (amount>=0),
	PRIMARY KEY (id),
	UNIQUE (link_id, month),
	FOREIGN KEY(link_id) REFERENCES vehicle_finance_links (id)
)""")


def downgrade():
    if op.get_bind().scalar(
        sa.text("SELECT EXISTS(SELECT FROM vehicle_finance_links)")
    ):
        raise RuntimeError("保留匹配审计，禁止降级")
    op.drop_table("vehicle_cost_period_allocations")
    op.drop_table("vehicle_finance_links")
