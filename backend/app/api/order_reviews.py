from datetime import datetime, timezone
from hashlib import sha256
from typing import Literal
from uuid import UUID, uuid4

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import lazyload, selectinload

from app.core.database import get_db
from app.core.permissions import (
    PERM_ORDER_READ, PERM_ORDER_UPDATE, PERM_ORDER_CHANGE_STATUS,
    require_permission, user_has_permission,
)
from app.models.order_review import reviews
from app.models.business_document import BusinessDocument as Doc, BusinessDocumentItem as Item
from app.models.user import Role, User
from app.schemas.common import success

router = APIRouter(prefix="/order-reviews", tags=["Orders"])
reader = require_permission(PERM_ORDER_READ)
r = reviews.c


class FollowUp(BaseModel):
    action: Literal["发起", "签收", "退回", "改派", "办结", "重开", "跟进"]
    note: str = Field(max_length=800)
    owner: UUID | None = None
    item_id: UUID | None = None
    snapshot: str
    revision: int = Field(ge=0)

    @field_validator("note")
    @classmethod
    def clean(cls, value):
        if not value.strip():
            raise ValueError("请填写复核说明")
        return value.strip()


async def staff(db):
    stmt = select(User).where(User.deleted_at.is_(None), User.is_active.is_(True)).options(
        lazyload("*"), selectinload(User.roles).lazyload("*"),
        selectinload(User.roles).selectinload(Role.permissions))
    return {u.id: u.real_name or u.username for u in (await db.scalars(stmt))
            if user_has_permission(u, PERM_ORDER_READ) and user_has_permission(u, PERM_ORDER_CHANGE_STATUS)}


async def context(db, order_id, lock=False):
    doc = select(Doc.updated_at, Doc.status).where(
        Doc.id == order_id, Doc.doc_type == "order", Doc.deleted_at.is_(None))
    items = select(Item.id, Item.item_name, Item.updated_at).where(
        Item.document_id == order_id, Item.lifecycle_status == "active").order_by(Item.id)
    row = (await db.execute(doc.with_for_update() if lock else doc)).first()
    if not row:
        raise HTTPException(404, "订单不存在")
    result = (await db.execute(items.with_for_update() if lock else items)).all()
    stamp = str(row.updated_at) + "|" + "|".join(
        f"{i.id}/{i.updated_at}" for i in result)
    return {i.id: i.item_name for i in result}, sha256(stamp.encode()).hexdigest(), row.status != "cancelled"


def actions(row, user, eligible):
    history = row.history
    if (not isinstance(history, list) or not history or
            any(not isinstance(h, dict) or not all(isinstance(h.get(k), str) for k in
                ("action", "by", "note", "at", "status")) for h in history)
            or history[-1]["status"] != row.status):
        return []
    result = []
    if row.author == user.id and user_has_permission(user, PERM_ORDER_UPDATE):
        if row.status == "已办结":
            result.append("重开")
        elif row.status in ("待签收", "已签收", "已退回"):
            result.extend(["改派", "跟进"])
    if row.owner == user.id and user.id in eligible:
        if row.status == "待签收":
            result.extend(["签收", "退回"])
        elif row.status == "已签收":
            result.extend(["跟进", "退回", "办结"])
    return result


@router.get("/")
async def inbox(db: AsyncSession = Depends(get_db), user: User = Depends(reader)):
    stmt = select(r.id, r.order_id, Doc.doc_no, r.status, r.item_name).join_from(
        reviews, Doc, Doc.id == r.order_id).where(
        Doc.deleted_at.is_(None), Doc.doc_type == "order",
        ((r.author == user.id) | (r.owner == user.id)), r.status != "已办结").order_by(r.updated_at.desc())
    return success([dict(row) for row in (await db.execute(stmt)).mappings()])


@router.get("/{order_id}")
async def detail(order_id: UUID, db: AsyncSession = Depends(get_db), user: User = Depends(reader)):
    items, snapshot, active = await context(db, order_id)
    eligible = await staff(db)
    writable = active and user_has_permission(user, PERM_ORDER_UPDATE)
    stmt = select(reviews).where(r.order_id == order_id,
        (r.author == user.id) | (r.owner == user.id)).order_by(r.updated_at.desc())
    rows = []
    for row in (await db.execute(stmt)).all():
        allowed = actions(row, user, eligible) if active else []
        if row.item_id and items.get(row.item_id) != row.item_name:
            allowed = [a for a in allowed if a == "退回"]
        rows.append(dict(id=row.id, status=row.status, item_name=row.item_name,
                         owner=eligible.get(row.owner, "不可用"), changed=row.snapshot != snapshot,
                         history=row.history if isinstance(row.history, list) else [], actions=allowed))
    return success(dict(rows=rows, items={str(k): v for k, v in items.items()}, snapshot=snapshot, writable=writable,
                        staff={str(k): v for k, v in eligible.items() if k != user.id} if writable else {}))


@router.post("/{order_id}/{review_id}")
async def update(order_id: UUID, review_id: UUID, data: FollowUp,
                 db: AsyncSession = Depends(get_db), user: User = Depends(reader)):
    items, snapshot, active = await context(db, order_id, True)
    if not active or data.snapshot != snapshot:
        raise HTTPException(409, "订单已变化，请刷新订单后再操作")
    eligible = await staff(db)
    row = (await db.execute(select(reviews).where(r.id == review_id).with_for_update())).first()
    if data.action == "发起":
        if not user_has_permission(user, PERM_ORDER_UPDATE):
            raise HTTPException(403, "没有发起权限")
        if row or data.revision or (data.item_id and data.item_id not in items):
            raise HTTPException(409, "复核已提交或明细已变化")
        owner, history = data.owner, []
    else:
        if not row or row.order_id != order_id or data.action not in actions(row, user, eligible):
            raise HTTPException(403, "无权操作或复核状态已变化")
        if len(row.history) != data.revision or (row.item_id and items.get(row.item_id) != row.item_name and data.action != "退回"):
            raise HTTPException(409, "复核或明细已变化，请刷新")
        owner = data.owner if data.action in ("改派", "重开") else row.owner
        history = row.history
    if data.action in ("发起", "改派", "重开") and (owner not in eligible or owner == user.id):
        raise HTTPException(400, "请选择有订单复核资格的其他经办人")
    status = {"发起": "待签收", "签收": "已签收", "退回": "已退回", "改派": "待签收",
              "重开": "待签收", "办结": "已办结"}.get(data.action)
    now = datetime.now(timezone.utc)
    status = status or row.status
    event = dict(action=data.action, note=data.note, by=user.real_name or user.username,
                 actor_id=str(user.id), owner_id=str(owner), owner=eligible.get(owner, "不可用"),
                 at=now.isoformat(), status=status)
    values = dict(status=status, owner=owner, updated_at=now, snapshot=snapshot, history=[*history, event])
    if row:
        await db.execute(reviews.update().where(r.id == review_id).values(**values))
    else:
        await db.execute(reviews.insert().values(id=review_id, order_id=order_id, author=user.id,
                         item_id=data.item_id, item_name=items.get(data.item_id, "整单"), **values))
    return success({"id": review_id})
