"""P4 settlement evidence. Voids retain snapshots without pinning corrected sources."""

import sqlalchemy as sa

from app.models.base import Base

TARGETS = {
    "fuel": "vehicle_fuel_records",
    "maintenance": "vehicle_maintenance_records",
    "certificate": "vehicle_certificates",
    "incident": "vehicle_incidents",
    "aerial": "aerial_vehicle_costs",
    "advance": "aerial_personnel_expenses",
}
C = sa.Column
links = sa.Table(
    "vehicle_finance_links",
    Base.metadata,
    C("id", sa.UUID, primary_key=True),
    C(
        "allocation_id",
        sa.UUID,
        sa.ForeignKey("finance_vehicle_allocations.id"),
        index=True,
    ),
    *[
        C(k + "_id", sa.UUID, sa.ForeignKey(t + ".id"), index=True)
        for k, t in TARGETS.items()
    ],
    C("snapshot", sa.JSON, nullable=False),
    C("amount", sa.Numeric(14, 2), sa.CheckConstraint("amount>0"), nullable=False),
    C("direction", sa.Text, sa.CheckConstraint("direction='expense'"), nullable=False),
    C("status", sa.Text, nullable=False),
    C("version", sa.Integer, nullable=False),
    C("created_by", sa.UUID, nullable=False),
    C(
        "created_at",
        sa.DateTime(timezone=True),
        server_default=sa.func.now(),
        nullable=False,
    ),
    C("reason", sa.Text, nullable=False),
    C("void_by", sa.UUID),
    C("void_at", sa.DateTime(timezone=True)),
    C("void_reason", sa.Text),
    C("request_id", sa.UUID, unique=True, nullable=False),
    C("void_request_id", sa.UUID, unique=True),
    sa.CheckConstraint("""(status='active' and version=1 and allocation_id is not null and
 num_nonnulls(fuel_id,maintenance_id,certificate_id,incident_id,aerial_id,advance_id)=1)
 or (status='void' and version=2 and void_request_id is not null and void_by is not null and void_reason is not null)"""),
)
periods = sa.Table(
    "vehicle_cost_period_allocations",
    Base.metadata,
    C("id", sa.UUID, primary_key=True),
    C("link_id", sa.UUID, sa.ForeignKey(links.c.id), nullable=False),
    C("month", sa.Date, nullable=False),
    C("amount", sa.Numeric(14, 2), sa.CheckConstraint("amount>=0"), nullable=False),
    sa.UniqueConstraint("link_id", "month"),
)
