from datetime import date
from uuid import uuid4

import pytest
from fastapi import HTTPException
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.order_reviews import FollowUp, detail, inbox, update
from app.models.business_document import BusinessDocument
from app.models.user import User, Role, Permission
from tests.test_aerial_receipt_matches import receipt_db


@pytest.mark.asyncio
async def test_review_roundtrip(receipt_db):
    engine, _ = receipt_db
    async with AsyncSession(engine, expire_on_commit=False) as db:
        role = Role(name="review", permissions=[Permission(code="system:super_admin", name="admin")])
        author, owner, other = [User(username=name, password_hash="test", roles=[role])
                                for name in ("author", "owner", "other")]
        doc = BusinessDocument(doc_type="order", doc_no="SO-review", project_name="Test",
                               order_date=date.today(), status="confirmed")
        db.add_all([author, owner, other, doc])
        await db.flush()
        panel = (await detail(doc.id, db, author))["data"]
        rid = uuid4()
        async def act(action, actor, rev):
            return await update(doc.id, rid, FollowUp(action=action, note="check", revision=rev,
                                owner=owner.id, snapshot=panel["snapshot"]), db, actor)
        await act("发起", author, 0)
        assert not (await inbox(db, other))["data"]
        with pytest.raises(HTTPException):
            await act("签收", other, 1)
        await act("退回", owner, 1)
        await act("改派", author, 2)
        with pytest.raises(HTTPException):
            await act("签收", owner, 1)
        await act("签收", owner, 3)
        await act("办结", owner, 4)
        assert not (await inbox(db, author))["data"]
        await act("重开", author, 5)
        assert len((await detail(doc.id, db, owner))["data"]["rows"][0]["history"]) == 6
        assert doc.status == "confirmed"
