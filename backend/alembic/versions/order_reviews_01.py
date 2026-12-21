"""Persistent order review threads."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import JSONB

revision = 'order_reviews_01'
down_revision = 'aerial_receipt_refunds_01'
branch_labels = depends_on = None


def upgrade():
    op.create_table(
        'order_reviews',
        sa.Column('id', sa.UUID(), primary_key=True),
        sa.Column('order_id', sa.UUID(), sa.ForeignKey('business_documents.id', ondelete='CASCADE'), nullable=False, index=True),
        sa.Column('author', sa.UUID(), nullable=False, index=True),
        sa.Column('owner', sa.UUID(), nullable=False, index=True),
        sa.Column('item_id', sa.UUID()),
        sa.Column('item_name', sa.Text(), nullable=False),
        sa.Column('snapshot', sa.Text(), nullable=False),
        sa.Column('status', sa.String(16), nullable=False),
        sa.Column('history', JSONB(), nullable=False),
        sa.Column('updated_at', sa.DateTime(timezone=True), nullable=False),
    )


def downgrade():
    op.drop_table('order_reviews')
