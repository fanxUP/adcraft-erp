"""Record cash receipts and partial refunds against aerial settlements."""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "aerial_receipt_refunds_01"
down_revision = "salary_operation_rules_01"
branch_labels = depends_on = None


def upgrade():
    op.create_table(
        "aerial_receipt_refunds",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("request_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column(
            "refund_entry_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("bank_ledger_entries.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "receipt_match_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("aerial_receipt_matches.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "settlement_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("aerial_ledger_settlements.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "ledger_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("aerial_daily_ledgers.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("amount", sa.Numeric(12, 2), nullable=False),
        sa.Column("status", sa.String(16), server_default="active", nullable=False),
        sa.Column("source_snapshot", postgresql.JSONB(), nullable=False),
        sa.Column("reason", sa.Text(), nullable=False),
        sa.Column(
            "created_by",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="SET NULL"),
        ),
        sa.Column("created_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.Column("updated_at", sa.DateTime(), server_default=sa.func.now(), nullable=False),
        sa.UniqueConstraint("request_id", name="uq_aerial_receipt_refund_request"),
        sa.CheckConstraint("amount > 0", name="ck_aerial_receipt_refund_amount_positive"),
        sa.CheckConstraint("status IN ('active')", name="ck_aerial_receipt_refund_status"),
        sa.CheckConstraint("length(trim(reason)) > 0", name="ck_aerial_receipt_refund_reason"),
    )
    op.create_index(
        "ix_aerial_receipt_refund_match_status",
        "aerial_receipt_refunds",
        ["receipt_match_id", "status"],
    )
    op.create_index(
        "ix_aerial_receipt_refund_bank_status",
        "aerial_receipt_refunds",
        ["refund_entry_id", "status"],
    )


def downgrade():
    bind = op.get_bind()
    if bind.scalar(sa.text("SELECT EXISTS (SELECT FROM aerial_receipt_refunds)")):
        raise RuntimeError("保留高空作业收款退款审计，禁止降级删除")
    op.drop_index("ix_aerial_receipt_refund_bank_status", table_name="aerial_receipt_refunds")
    op.drop_index("ix_aerial_receipt_refund_match_status", table_name="aerial_receipt_refunds")
    op.drop_table("aerial_receipt_refunds")
