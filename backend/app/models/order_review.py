from sqlalchemy import Column, DateTime, ForeignKey, String, Table, Text, Uuid
from sqlalchemy.dialects.postgresql import JSONB

from app.models.base import Base

reviews = Table(
    "order_reviews", Base.metadata,
    Column("id", Uuid, primary_key=True),
    Column("order_id", Uuid, ForeignKey("business_documents.id", ondelete="CASCADE"), nullable=False, index=True),
    Column("author", Uuid, nullable=False, index=True),
    Column("owner", Uuid, nullable=False, index=True),
    Column("item_id", Uuid),
    Column("item_name", Text, nullable=False),
    Column("snapshot", Text, nullable=False),
    Column("status", String(16), nullable=False),
    Column("history", JSONB, nullable=False),
    Column("updated_at", DateTime(timezone=True), nullable=False),
)
