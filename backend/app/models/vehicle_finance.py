"""Single vehicle per source. Personnel are independent to avoid multiplying amounts."""

import sqlalchemy as sa

from app.models.base import Base


def sources():
    return [
        sa.Column(key, sa.UUID, sa.ForeignKey(table + ".id", ondelete="CASCADE"))
        for key, table in [
            ("entry_id", "bank_ledger_entries"),
            ("expense_id", "expenses"),
            ("cost_id", "project_costs"),
            ("payment_id", "payments"),
            ("payable_id", "payable_payments"),
        ]
    ] + [
        sa.CheckConstraint(
            "num_nonnulls(entry_id,expense_id,cost_id,payment_id,payable_id)=1"
        )
    ]


allocations = sa.Table(
    "finance_vehicle_allocations",
    Base.metadata,
    sa.Column("id", sa.UUID, primary_key=True),
    *sources(),
    sa.Column("vehicle_id", sa.UUID, sa.ForeignKey("vehicles.id"), index=True),
    sa.Column("aerial_id", sa.UUID, sa.ForeignKey("aerial_vehicles.id"), index=True),
    sa.CheckConstraint("num_nonnulls(vehicle_id,aerial_id)=1"),
    sa.Column("plate", sa.Text, nullable=False),
    sa.Column("name", sa.Text),
    sa.Column(
        "amount", sa.Numeric(14, 2), sa.CheckConstraint("amount>0"), nullable=False
    ),
    sa.Column("nature", sa.String(32), nullable=False),
    sa.Column("month", sa.String(7)),
    sa.Column("reason", sa.Text),
    sa.Column("insurance", sa.Text),
    sa.Column("policy_start", sa.Date),
    sa.Column("policy_end", sa.Date),
    sa.Column(
        "refund_of",
        sa.UUID,
        sa.ForeignKey("bank_ledger_entries.id", ondelete="RESTRICT"),
    ),
    *[
        sa.UniqueConstraint(k)
        for k in ("entry_id", "expense_id", "cost_id", "payment_id", "payable_id")
    ],
)
people = sa.Table(
    "finance_personnel_links",
    Base.metadata,
    sa.Column("id", sa.UUID, primary_key=True),
    *sources(),
    sa.Column("employee_id", sa.UUID, sa.ForeignKey("employees.id"), index=True),
    sa.Column("external_id", sa.UUID, sa.ForeignKey("aerial_personnel.id")),
    sa.Column("driver_id", sa.UUID, sa.ForeignKey("vehicle_drivers.id")),
    sa.CheckConstraint("num_nonnulls(employee_id,external_id,driver_id)=1"),
    sa.Column("role", sa.String(16), nullable=False),
    sa.Column("name", sa.Text, nullable=False),
)

from app.models import vehicle_links as vehicle_links  # noqa: E402
