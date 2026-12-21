"""高空作业车台账模块 — Service 层"""

from app.services.vehicle_people import bind, check_dispatch
from app.models.aerial import AerialPersonnel
from app.core.file_security import read_upload

import hashlib
import json
import os
import random
import uuid
from datetime import datetime, date
from decimal import Decimal
from typing import Optional

from sqlalchemy import and_, or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.models.aerial import AerialDailyLedger, AerialAttendanceRecord, AerialLedgerParticipant, AerialLedgerSettlement
from app.models.attendance import AttendanceBusinessSource
from app.models.notification import Notification
from app.repositories.aerial_repo import AerialRepository
from app.services.aerial_profit import DETAILS, VERSION, differences, money, profits, verify_detail


class AerialService:
    def __init__(self, db: AsyncSession, current_user=None, ip_address: str = ""):
        self.db = db
        self.current_user = current_user
        self.ip_address = ip_address
        self.repo = AerialRepository(db)

    def _user_id(self):
        return self.current_user.id if self.current_user else None

    # ── 高空车档案 ──────────────────────────────────────────────────────────

    async def list_vehicles(self, keyword="", status="", page=1, page_size=20):
        skip = (page - 1) * page_size
        items, total = await self.repo.list_vehicles(keyword, status, skip, page_size)
        return [self._vehicle_to_dict(v) for v in items], total

    async def get_vehicle(self, vehicle_id: str):
        obj = await self.repo.get_vehicle(uuid.UUID(vehicle_id))
        if not obj:
            raise ValueError("高空车不存在")
        return self._vehicle_to_dict(obj)

    async def create_vehicle(self, data: dict):
        plate = data.get("plate_number", "").strip()
        if not plate:
            raise ValueError("车牌号不能为空")
        existing = await self.repo.get_vehicle_by_plate(plate)
        if existing:
            raise ValueError(f"车牌号 {plate} 已存在")
        if "default_personnel_id" in data and data.get("default_personnel_id"):
            data["default_personnel_id"] = uuid.UUID(data["default_personnel_id"])
        elif "default_personnel_id" in data:
            data["default_personnel_id"] = None
        if data.get("purchase_date"):
            data["purchase_date"] = datetime.fromisoformat(data["purchase_date"])
        else:
            data["purchase_date"] = None
        if data.get("insurance_expire_date"):
            data["insurance_expire_date"] = datetime.fromisoformat(data["insurance_expire_date"])
        else:
            data["insurance_expire_date"] = None
        if data.get("inspection_expire_date"):
            data["inspection_expire_date"] = datetime.fromisoformat(data["inspection_expire_date"])
        else:
            data["inspection_expire_date"] = None
        if data.get("maintenance_due_date"):
            data["maintenance_due_date"] = datetime.fromisoformat(data["maintenance_due_date"])
        else:
            data["maintenance_due_date"] = None
        obj = await self.repo.create_vehicle(data)
        return self._vehicle_to_dict(obj)

    async def update_vehicle(self, vehicle_id: str, data: dict):
        obj = await self.repo.get_vehicle(uuid.UUID(vehicle_id))
        if not obj:
            raise ValueError("高空车不存在")
        if "plate_number" in data and data["plate_number"] != obj.plate_number:
            existing = await self.repo.get_vehicle_by_plate(data["plate_number"])
            if existing:
                raise ValueError(f"车牌号 {data['plate_number']} 已存在")
        if "default_personnel_id" in data:
            val = data.get("default_personnel_id")
            if val:
                data["default_personnel_id"] = uuid.UUID(val)
            else:
                # 显式清空默认人员（repo.update_vehicle 跳过 None，需直接置空）
                obj.default_personnel_id = None
                await self.db.flush()
                data.pop("default_personnel_id", None)
        for k in ["purchase_date", "insurance_expire_date", "inspection_expire_date", "maintenance_due_date"]:
            if data.get(k):
                data[k] = datetime.fromisoformat(data[k])
            elif k in data:
                data[k] = None
        obj = await self.repo.update_vehicle(obj, data)
        return self._vehicle_to_dict(obj)

    async def delete_vehicle(self, vehicle_id: str) -> dict:
        obj = await self.repo.get_vehicle(uuid.UUID(vehicle_id))
        if not obj:
            raise ValueError("高空车不存在")
        await self.repo.soft_delete_vehicle(obj)
        return self._vehicle_to_dict(obj)

    def _vehicle_to_dict(self, v):
        return {
            "id": str(v.id),
            "plate_number": v.plate_number,
            "vehicle_name": v.vehicle_name,
            "brand_model": v.brand_model,
            "max_working_height": v.max_working_height,
            "platform_capacity": v.platform_capacity,
            "purchase_date": v.purchase_date.isoformat() if v.purchase_date else None,
            "status": v.status,
            "default_personnel_id": str(v.default_personnel_id) if v.default_personnel_id else None,
            "default_personnel_name": v.default_personnel.name if v.default_personnel else None,
            "insurance_expire_date": v.insurance_expire_date.isoformat() if v.insurance_expire_date else None,
            "inspection_expire_date": v.inspection_expire_date.isoformat() if v.inspection_expire_date else None,
            "maintenance_due_date": v.maintenance_due_date.isoformat() if v.maintenance_due_date else None,
            "remark": v.remark,
            "created_at": v.created_at.isoformat() if v.created_at else None,
            "updated_at": v.updated_at.isoformat() if v.updated_at else None,
        }

    # ── 人员 ──────────────────────────────────────────────────────────────

    async def list_personnel(self, keyword="", status="", page=1, page_size=20):
        skip = (page - 1) * page_size
        items, total = await self.repo.list_personnel(keyword, status, skip, page_size)
        return [self._personnel_to_dict(d) for d in items], total

    async def get_personnel(self, personnel_id: str):
        obj = await self.repo.get_personnel(uuid.UUID(personnel_id))
        if not obj:
            raise ValueError("人员不存在")
        return self._personnel_to_dict(obj)

    async def create_personnel(self, data: dict):
        if not data.get("name", "").strip():
            raise ValueError("人员姓名不能为空")
        if data.get("license_expire_date"):
            data["license_expire_date"] = datetime.fromisoformat(data["license_expire_date"])
        else:
            data["license_expire_date"] = None
        linked = await bind(self.db, AerialPersonnel, data, user=self.current_user)
        obj = await self.repo.create_personnel(data)
        if linked:
            await self._audit_employee_link(obj)
        return self._personnel_to_dict(obj)

    async def delete_personnel(self, personnel_id: str) -> dict:
        obj = await self.repo.get_personnel(uuid.UUID(personnel_id))
        if not obj:
            raise ValueError("人员不存在")
        await self.repo.soft_delete_personnel(obj)
        return self._personnel_to_dict(obj)

    async def update_personnel(self, personnel_id: str, data: dict):
        obj = await self.repo.get_personnel(uuid.UUID(personnel_id))
        if not obj:
            raise ValueError("人员不存在")
        if data.get("license_expire_date"):
            data["license_expire_date"] = datetime.fromisoformat(data["license_expire_date"])
        else:
            data["license_expire_date"] = None
        linked = await bind(self.db, AerialPersonnel, data, obj, user=self.current_user)
        obj = await self.repo.update_personnel(obj, data)
        if linked:
            await self._audit_employee_link(obj)
        return self._personnel_to_dict(obj)

    async def _audit_employee_link(self, obj):
        from app.services.operation_log_service import log_operation
        await log_operation(
            self.db, self._user_id(), self.current_user.real_name if self.current_user else None,
            "aerial_personnel", obj.id, "bind_employee", self.ip_address,
            before_data={"employee_id": None}, after_data={"employee_id": str(obj.employee_id)},
        )

    def _personnel_to_dict(self, d):
        return {
            "id": str(d.id),
            "employee_id": str(d.employee_id) if d.employee_id else None,
            "name": d.name,
            "phone": d.phone,
            "gender": d.gender,
            "ethnicity": d.ethnicity,
            "license_no": d.license_no,
            "license_type": d.license_type,
            "license_expire_date": d.license_expire_date.isoformat() if d.license_expire_date else None,
            "is_external": d.is_external,
            "personnel_type": d.personnel_type,
            "status": d.status,
            "remark": d.remark,
            "id_card_no": d.id_card_no,
            "id_card_front_url": d.id_card_front_url,
            "id_card_back_url": d.id_card_back_url,
            "bank_card_no": d.bank_card_no,
            "bank_name": d.bank_name,
            "bank_account_name": d.bank_account_name,
            "created_at": d.created_at.isoformat() if d.created_at else None,
            "updated_at": d.updated_at.isoformat() if d.updated_at else None,
        }

    # ── 每日台账 ────────────────────────────────────────────────────────────

    async def list_ledgers(self, page=1, page_size=20, sort_by="", sort_order="desc", **filters):
        skip = (page - 1) * page_size
        items, total = await self.repo.list_ledgers(
            skip=skip, limit=page_size, sort_by=sort_by or None, sort_order=sort_order, **filters
        )
        return [self._ledger_to_dict(l) for l in items], total

    async def get_ledger_totals(self, **filters) -> dict:
        """当前筛选条件下的合计（数量/应收/已收/欠款），供列表底部合计行使用。"""
        return await self.repo.summarize_ledgers(**filters)

    async def list_work_locations(self) -> list[str]:
        """台账作业地点去重列表（按出现次数降序），供筛选下拉框使用。"""
        return await self.repo.list_work_locations()

    async def get_ledger(self, ledger_id: str):
        obj = await self.repo.get_ledger(uuid.UUID(ledger_id))
        if not obj:
            raise ValueError("台账不存在")
        return self._ledger_to_dict_detail(obj)

    async def create_ledger(self, data: dict):
        from app.schemas.aerial import AerialLedgerCreate
        participants = data.pop("participants", None)
        allowed = set(AerialLedgerCreate.model_fields) | {"vehicle_direct_cost", "reimbursement_amount"}
        data = {k: v for k, v in data.items() if k in allowed}
        if not data.get("work_date"):
            raise ValueError("出车日期不能为空")
        if not data.get("aerial_vehicle_id"):
            raise ValueError("高空车不能为空")
        if not data.get("personnel_id"):
            raise ValueError("人员不能为空")
        if not data.get("work_location", "").strip():
            raise ValueError("作业地点不能为空")

        # 转换类型
        data["aerial_vehicle_id"] = uuid.UUID(data["aerial_vehicle_id"])
        data["personnel_id"] = uuid.UUID(data["personnel_id"])
        await check_dispatch(self.db, AerialPersonnel, data["personnel_id"], data.get("work_date"))
        data["work_date"] = datetime.fromisoformat(data["work_date"]) if isinstance(data["work_date"], str) else data["work_date"]

        for k in ["planned_start_time", "planned_end_time", "actual_start_time", "actual_end_time", "payment_time"]:
            if data.get(k) and isinstance(data[k], str):
                data[k] = datetime.fromisoformat(data[k])
            elif k in data and not data.get(k):
                data[k] = None

        # 冗余车牌号
        vehicle = await self.repo.get_vehicle(data["aerial_vehicle_id"])
        if vehicle:
            data["plate_number"] = vehicle.plate_number

        # 计算金额
        data = {**data, **self._calc_amounts(data)}

        # 设置创建人
        data["created_by"] = self._user_id()

        # 自动生成台账编号（带重试机制防止并发重复）
        today_str = date.today().strftime("%Y%m%d")
        count = await self.repo.count_ledgers_today(date.today())
        max_retries = 5
        obj = None
        for attempt in range(max_retries):
            if attempt == 0:
                data["ledger_no"] = f"GT-{today_str}-{count + 1:03d}"
            else:
                # 并发冲突时加随机后缀
                suffix = random.randint(100, 999)
                data["ledger_no"] = f"GT-{today_str}-{count + 1 + attempt:03d}-{suffix}"
            try:
                obj = await self.repo.create_ledger(data)
                break
            except IntegrityError:
                await self.db.rollback()
                if attempt == max_retries - 1:
                    raise ValueError("台账编号生成失败，请稍后重试")

        await self._replace_participants(obj, participants)
        return self._ledger_to_dict(obj)

    async def update_ledger(self, ledger_id: str, data: dict):
        from app.schemas.aerial import AerialLedgerUpdate
        participants = data.pop("participants", None)
        allowed = set(AerialLedgerUpdate.model_fields) | {"vehicle_direct_cost", "reimbursement_amount"}
        data = {k: v for k, v in data.items() if k in allowed}
        obj = await self.repo.get_ledger(uuid.UUID(ledger_id), lock=True)
        if not obj:
            raise ValueError("台账不存在")

        # 转换类型
        for k in ["aerial_vehicle_id", "personnel_id"]:
            if data.get(k):
                data[k] = uuid.UUID(data[k])
        for k in ["work_date", "planned_start_time", "planned_end_time", "actual_start_time", "actual_end_time", "payment_time"]:
            if data.get(k) and isinstance(data[k], str):
                data[k] = datetime.fromisoformat(data[k])
            elif k in data and not data.get(k):
                data[k] = None

        if data.get("personnel_id", obj.personnel_id) != obj.personnel_id or data.get("work_date", obj.work_date) != obj.work_date:
            await check_dispatch(self.db, AerialPersonnel, data.get("personnel_id", obj.personnel_id), data.get("work_date", obj.work_date))

        # 如果改了车辆，更新冗余车牌号
        if "aerial_vehicle_id" in data:
            vehicle = await self.repo.get_vehicle(data["aerial_vehicle_id"])
            if vehicle:
                data["plate_number"] = vehicle.plate_number

        before = self._ledger_to_dict(obj)

        for field, (relation, _, label) in DETAILS.items():
            if data.get(field) is not None and getattr(obj, relation) and money(data[field]) != money(before[field]):
                raise ValueError(f"已有{label}明细，请通过明细修改")
        if (obj.vehicle_costs or obj.expenses) and data.get("aerial_vehicle_id", obj.aerial_vehicle_id) != obj.aerial_vehicle_id:
            raise ValueError("请先解除关联车费再更换车辆")
        merged = {**before, **{k: v for k, v in data.items() if v is not None}}
        if data.get("final_amount") is None and any(
            data.get(k) is not None and money(data[k]) != money(before[k])
            for k in ("receivable_amount", "discount_amount")
        ):
            merged.pop("final_amount", None)
        data = {**data, **self._calc_amounts(merged)}

        primary_changed = data.get("personnel_id", obj.personnel_id) != obj.personnel_id
        identity_fields = (
            "personnel_id", "aerial_vehicle_id", "work_date", "ledger_no",
            "actual_start_time", "actual_end_time",
        )
        business_identity_changed = any(
            field in data and data[field] != getattr(obj, field)
            for field in identity_fields
        )
        active_participants = [person for person in obj.participants if person.is_active]
        if participants is None and primary_changed:
            participants = [
                {
                    "personnel_id": str(person.personnel_id),
                    "role": person.role,
                    "work_start_time": person.work_start_time,
                    "work_end_time": person.work_end_time,
                    "allowance_basis": person.allowance_basis,
                }
                for person in active_participants
                if person.personnel_id != obj.personnel_id
            ]
        if participants is not None or business_identity_changed:
            participant_ids = [person.id for person in obj.participants]
            decided_source = await self.db.scalar(
                select(AttendanceBusinessSource.id)
                .where(
                    or_(
                        and_(
                            AttendanceBusinessSource.source_type == "aerial_ledger_primary",
                            AttendanceBusinessSource.source_id == obj.id,
                        ),
                        and_(
                            AttendanceBusinessSource.source_type == "aerial_participant",
                            AttendanceBusinessSource.source_id.in_(participant_ids or [uuid.UUID(int=0)]),
                        ),
                    ),
                )
                .limit(1)
            )
            if decided_source:
                raise ValueError("已有已审核的出勤依据，请先完成人工复核并保留原始依据后再修改作业信息")
        obj = await self.repo.update_ledger(obj, data)
        if participants is not None:
            await self._replace_participants(obj, participants)

        return self._ledger_to_dict(obj)

    async def _replace_participants(self, ledger: AerialDailyLedger, raw_participants):
        participants = list(raw_participants or [])
        primary_id = ledger.personnel_id
        primary = next(
            (item for item in participants if uuid.UUID(str(item["personnel_id"])) == primary_id),
            None,
        )
        if primary is None:
            participants.insert(0, {"personnel_id": str(primary_id), "role": "operator"})
        else:
            primary["role"] = "operator"
        if len(participants) > 20:
            raise ValueError("单条作业最多登记20名参与人")

        normalized = []
        seen = set()
        for item in participants:
            personnel_id = uuid.UUID(str(item.get("personnel_id") or ""))
            role = item.get("role") or "assistant"
            if role not in {"operator", "driver", "assistant", "technician"}:
                raise ValueError("参与人角色无效")
            key = personnel_id, role
            if key in seen:
                raise ValueError("同一人员角色不能重复登记")
            seen.add(key)
            person = await self.repo.get_personnel(personnel_id)
            if not person or person.status != "active":
                raise ValueError("参与人档案不存在或已停用")
            work_start = item.get("work_start_time")
            work_end = item.get("work_end_time")
            if isinstance(work_start, str):
                work_start = datetime.fromisoformat(work_start)
            if isinstance(work_end, str):
                work_end = datetime.fromisoformat(work_end)
            if work_start and work_end and work_end < work_start:
                raise ValueError("参与人结束时间不能早于开始时间")
            normalized.append({
                "personnel": person,  # Keep the validated relationship loaded for async serialization.
                "personnel_id": personnel_id,
                "role": role,
                "work_start_time": work_start,
                "work_end_time": work_end,
                "allowance_basis": item.get("allowance_basis"),
            })

        current = [person for person in ledger.participants if person.is_active]
        for person in current:
            person.is_active = False
            person.updated_by = self._user_id()
        await self.db.flush()
        created = [
            AerialLedgerParticipant(
                ledger_id=ledger.id,
                created_by=self._user_id(),
                updated_by=self._user_id(),
                **item,
            )
            for item in normalized
        ]
        self.db.add_all(created)
        ledger.participants.extend(created)
        await self.db.flush()

    async def settle_ledger(self, ledger_id: str, data: dict) -> dict:
        """登记收款：本次收款累加到实收，自动更新收款状态。"""
        obj = await self.repo.get_ledger(uuid.UUID(ledger_id), lock=True)
        if not obj:
            raise ValueError("台账不存在")
        amount = float(money(data.get("amount")))
        if amount <= 0:
            raise ValueError("本次收款金额必须大于 0")
        if obj.settlement_type in ("free", "included_in_order") or obj.payment_status in ("free", "included_in_order"):
            raise ValueError("免费或订单内结算作业不能单独收款")
        unpaid = float(obj.final_amount) - float(obj.received_amount)
        if amount > unpaid + 1e-6:
            raise ValueError(f"本次收款金额不能超过未收金额 {unpaid:.2f} 元")
        merged = self._ledger_to_dict(obj)
        merged["received_amount"] = float(obj.received_amount) + amount
        pay_time = None
        if data.get("payment_time"):
            t = data["payment_time"]
            pay_time = datetime.fromisoformat(t) if isinstance(t, str) else t
            merged["payment_time"] = pay_time
        calc = self._calc_amounts(merged)
        updates = {
            "received_amount": calc["received_amount"],
            "unpaid_amount": calc["unpaid_amount"],
            "payment_status": calc["payment_status"],
            "gross_profit": calc["gross_profit"],
            "estimated_profit": calc["estimated_profit"],
        }
        if data.get("payment_method"):
            updates["payment_method"] = data["payment_method"]
        if pay_time is not None:
            updates["payment_time"] = pay_time
        await self.repo.create_settlement({
            "ledger_id": obj.id,
            "amount": amount,
            "payment_method": data.get("payment_method"),
            "payment_time": pay_time,
            "payee_id": uuid.UUID(data["payee_id"]) if data.get("payee_id") else None,
            "remark": (data.get("remark") or "").strip() or None,
            "created_by": self._user_id(),
        })
        obj = await self.repo.update_ledger(obj, updates)
        return self._ledger_to_dict(obj)

    async def list_settlements(self, ledger_id: str) -> list:
        items = await self.repo.list_settlements(uuid.UUID(ledger_id))
        return [self._settlement_to_dict(s) for s in items]

    async def delete_settlement(self, ledger_id: str, settlement_id: str) -> dict:
        """删除一条结算流水，并按剩余流水重算台账聚合（实收/未收/收款状态/利润）。"""
        s = await self.repo.get_settlement(uuid.UUID(settlement_id))
        if not s or s.ledger_id != uuid.UUID(ledger_id):
            raise ValueError("结算记录不存在")
        ledger = await self.repo.get_ledger(s.ledger_id, lock=True)
        if not ledger:
            raise ValueError("台账不存在")
        s = await self.repo.get_settlement(uuid.UUID(settlement_id), lock=True)
        if not s or uuid.UUID(str(s.ledger_id)) != uuid.UUID(str(ledger.id)):
            raise ValueError("结算记录不存在")
        # Preserve legacy direct receipts which predate settlement rows.
        baseline = money(ledger.received_amount) - sum(
            (money(row.amount) for row in ledger.settlements if not getattr(row, "is_voided", False)),
            money(0),
        )
        if baseline < 0:
            raise ValueError("实收小于结算明细，请先核对")
        await self.repo.delete_settlement(s)
        remaining = await self.repo.sum_settlements(ledger.id)
        merged = self._ledger_to_dict(ledger)
        merged["received_amount"] = baseline + money(remaining)
        calc = self._calc_amounts(merged)
        last = await self.repo.last_settlement(ledger.id)
        ledger.payment_method = last.payment_method if last else None
        ledger.payment_time = last.payment_time if last else None
        obj = await self.repo.update_ledger(ledger, {
            "received_amount": calc["received_amount"],
            "unpaid_amount": calc["unpaid_amount"],
            "payment_status": calc["payment_status"],
            "gross_profit": calc["gross_profit"],
            "estimated_profit": calc["estimated_profit"],
        })
        return self._ledger_to_dict(obj)

    def _settlement_to_dict(self, s):
        return {
            "id": str(s.id),
            "ledger_id": str(s.ledger_id),
            "amount": float(s.amount),
            "payment_method": s.payment_method,
            "payment_time": s.payment_time.isoformat() if s.payment_time else None,
            "payee_id": str(s.payee_id) if s.payee_id else None,
            "payee_name": s.payee.name if s.payee else None,
            "remark": s.remark,
            "created_by": str(s.created_by) if s.created_by else None,
            "created_at": s.created_at.isoformat() if s.created_at else None,
            "is_voided": bool(getattr(s, "is_voided", False)),
            "reversal_reason": getattr(s, "reversal_reason", None),
            "receipt_matches": [
                {
                    "id": str(match.id),
                    "bank_entry_id": str(match.bank_entry_id),
                    "amount": float(match.amount),
                    "refunded_amount": float(sum(
                        (Decimal(str(refund.amount)) for refund in (getattr(match, "refunds", None) or []) if refund.status == "active"),
                        Decimal("0.00"),
                    )),
                    "net_amount": float(
                        Decimal(str(match.amount)) - sum(
                            (Decimal(str(refund.amount)) for refund in (getattr(match, "refunds", None) or []) if refund.status == "active"),
                            Decimal("0.00"),
                        )
                    ),
                    "mode": match.mode,
                    "status": match.status,
                    "reason": match.reason,
                    "reversal_reason": match.reversal_reason,
                    "refunds": [
                        {
                            "id": str(refund.id),
                            "refund_entry_id": str(refund.refund_entry_id),
                            "amount": float(refund.amount),
                            "reason": refund.reason,
                            "created_at": refund.created_at.isoformat() if refund.created_at else None,
                        }
                        for refund in (getattr(match, "refunds", None) or [])
                        if refund.status == "active"
                    ],
                }
                for match in (getattr(s, "receipt_matches", None) or [])
            ],
        }

    async def delete_ledger(self, ledger_id: str) -> dict:
        obj = await self.repo.get_ledger(uuid.UUID(ledger_id), lock=True)
        if not obj:
            raise ValueError("台账不存在")

        await self.repo.delete_ledger(obj)
        return self._ledger_to_dict(obj)

    def _calc_amounts(self, data: dict) -> dict:
        receivable = money(data.get("receivable_amount"))
        discount = money(data.get("discount_amount"))
        final = receivable - discount if data.get("final_amount") is None else money(data["final_amount"])
        received = money(data.get("received_amount"))
        if received > final:
            raise ValueError("最终金额不能低于实收金额")
        excluded = {"free", "included_in_order"}
        standalone = data.get("settlement_type") not in excluded and data.get("payment_status") not in excluded
        result = {
            "receivable_amount": float(receivable),
            "discount_amount": float(discount),
            "final_amount": float(final),
            "received_amount": float(received),
            "unpaid_amount": float(final - received) if standalone else 0,
            **profits(dict(data, final_amount=final)),
        }

        # 收款状态自动判断
        if received >= final and final > 0:
            result["payment_status"] = "paid"
        elif received > 0:
            result["payment_status"] = "partial"
        elif data.get("payment_status") not in ("credit", "free", "included_in_order"):
            result["payment_status"] = "unpaid"
        else:
            result["payment_status"] = data.get("payment_status")

        # 里程
        start = data.get("start_mileage")
        end = data.get("end_mileage")
        if start is not None and end is not None:
            result["distance_km"] = float(end) - float(start)

        return result

    def _ledger_to_dict(self, l):
        return {
            "id": str(l.id),
            "ledger_no": l.ledger_no,
            "work_date": l.work_date.strftime("%Y-%m-%d") if l.work_date else None,
            "aerial_vehicle_id": str(l.aerial_vehicle_id),
            "plate_number": l.plate_number,
            "personnel_id": str(l.personnel_id),
            "name": l.personnel.name if l.personnel else None,
            "assistant_names": l.assistant_names,
            "participants": [
                {
                    "id": str(person.id),
                    "personnel_id": str(person.personnel_id),
                    "name": person.personnel.name if person.personnel else None,
                    "employee_id": str(person.personnel.employee_id) if person.personnel and person.personnel.employee_id else None,
                    "role": person.role,
                    "work_start_time": person.work_start_time.isoformat() if person.work_start_time else None,
                    "work_end_time": person.work_end_time.isoformat() if person.work_end_time else None,
                    "allowance_basis": person.allowance_basis,
                }
                for person in (l.participants or []) if person.is_active
            ],
            "customer_name": l.customer_name,
            "contact_name": l.contact_name,
            "contact_phone": l.contact_phone,
            "related_order_no": l.related_order_no,
            "related_task_no": l.related_task_no,
            "work_location": l.work_location,
            "work_type": l.work_type,
            "work_content": l.work_content,
            "billing_method": l.billing_method,
            "unit_price": float(l.unit_price),
            "quantity": float(l.quantity),
            "receivable_amount": float(l.receivable_amount),
            "discount_amount": float(l.discount_amount),
            "final_amount": float(l.final_amount),
            "received_amount": float(l.received_amount),
            "unpaid_amount": 0 if (l.settlement_type in ("free", "included_in_order")
                                   or l.payment_status in ("free", "included_in_order")) else float(l.unpaid_amount),
            "settlement_type": l.settlement_type,
            "payment_status": l.payment_status,
            "payment_method": l.payment_method,
            "payment_time": l.payment_time.isoformat() if l.payment_time else None,
            "personnel_wage_amount": float(l.personnel_wage_amount),
            "reimbursement_amount": float(l.reimbursement_amount),
            "vehicle_direct_cost": float(l.vehicle_direct_cost),
            **profits(vars(l)),
            "abnormal_flag": l.abnormal_flag,
            "abnormal_description": l.abnormal_description,
            "remark": l.remark,
            "created_at": l.created_at.isoformat() if l.created_at else None,
        }

    def _ledger_to_dict_detail(self, l):
        d = self._ledger_to_dict(l)
        d.update({
            "detail_differences": differences(l),
            "stored_gross_profit": float(l.gross_profit),
            "stored_estimated_profit": float(l.estimated_profit),
            "planned_start_time": l.planned_start_time.isoformat() if l.planned_start_time else None,
            "planned_end_time": l.planned_end_time.isoformat() if l.planned_end_time else None,
            "actual_start_time": l.actual_start_time.isoformat() if l.actual_start_time else None,
            "actual_end_time": l.actual_end_time.isoformat() if l.actual_end_time else None,
            "start_mileage": float(l.start_mileage) if l.start_mileage else None,
            "end_mileage": float(l.end_mileage) if l.end_mileage else None,
            "distance_km": float(l.distance_km) if l.distance_km else None,
            "invoice_required": l.invoice_required,
            "invoice_status": l.invoice_status,
            "created_by": str(l.created_by) if l.created_by else None,
        })
        return d

    # ── 人员垫付 ──────────────────────────────────────────────────────────

    async def _refresh_cost(self, ledger, field, amount):
        values = {field: float(money(amount))}
        values.update(profits({**vars(ledger), **values}))
        await self.repo.update_ledger(ledger, values)

    async def preview_profits(self):
        digest = hashlib.sha256(VERSION.encode())
        items, conflicts = [], []
        estimated = gross = delta = money(0)
        for row in await self.repo.profit_snapshot(DETAILS):
            before = {key: float(row[key]) for key in ("gross_profit", "estimated_profit")}
            after = profits(row)
            issues = differences(row, snapshot=True)
            record = dict(id=str(row["id"]), ledger_no=row["ledger_no"], before=before, after=after,
                          detail_differences=issues)
            digest.update(json.dumps(dict(row), default=str, sort_keys=True).encode())
            if issues:
                conflicts.append(record)
            if before != after:
                items.append(record)
            estimated += money(after["estimated_profit"])
            gross += money(after["gross_profit"])
            delta += money(after["estimated_profit"]) - money(before["estimated_profit"])
        return dict(formula_version=VERSION, snapshot_sha256=digest.hexdigest(), items=items,
                    conflicts=conflicts, estimated_after=float(estimated), gross_after=float(gross),
                    estimated_delta=float(delta))

    async def list_expenses(self, page=1, page_size=20, **filters):
        skip = (page - 1) * page_size
        items, total = await self.repo.list_expenses(skip=skip, limit=page_size, **filters)
        from app.services.vehicle_links import annotate
        return await annotate(self.db, "advance", [self._expense_to_dict(e) for e in items]), total

    async def create_expense(self, data: dict):
        if not data.get("ledger_id"):
            raise ValueError("关联台账不能为空")
        data["amount"] = money(data.get("amount"))
        if data["amount"] <= 0:
            raise ValueError("金额必须大于 0")

        data["ledger_id"] = uuid.UUID(data["ledger_id"])
        data["personnel_id"] = uuid.UUID(data["personnel_id"])
        data["expense_date"] = datetime.fromisoformat(data["expense_date"]) if isinstance(data.get("expense_date"), str) else data.get("expense_date", datetime.now())

        # 校验台账存在
        ledger = await self.repo.get_ledger(data["ledger_id"], lock=True)
        if not ledger:
            raise ValueError("关联台账不存在")

        verify_detail(ledger, "reimbursement_amount")
        for key in ("reviewed_at", "reviewed_by", "reimbursed_at", "reimbursed_by", "id"):
            data.pop(key, None)
        data["review_status"] = "pending"
        data["reimbursement_status"] = "pending_reimbursement"

        obj = await self.repo.create_expense(data)

        # 更新台账报销金额（重新汇总该台账全部垫付，避免重复累加）
        total_reimbursed = await self._sum_expenses_for_ledger(obj.ledger_id)
        await self._refresh_cost(ledger, "reimbursement_amount", total_reimbursed)
        return self._expense_to_dict(obj)

    async def review_detail(self, kind, key, status):
        if status not in ("approved", "rejected"):
            raise ValueError("审核状态无效")
        advance = kind == "advance"
        obj = await (self.repo.get_expense(key) if advance else self.repo.get_cost(key))
        if not obj or obj.review_status != "pending":
            raise ValueError("仅待审核记录可审核")
        ledger = await self.repo.get_ledger(obj.ledger_id, lock=True) if obj.ledger_id else None
        if ledger:
            verify_detail(ledger, "reimbursement_amount" if advance else "vehicle_direct_cost")
        obj.review_status = status
        obj.reviewed_by = self._user_id()
        obj.reviewed_at = datetime.now()
        await self.db.flush()
        if ledger:
            if advance:
                await self._refresh_cost(ledger, "reimbursement_amount", await self._sum_expenses_for_ledger(ledger.id))
            else:
                await self._refresh_vehicle_costs({ledger.id: ledger})
        return {"id": str(key), "review_status": status}

    async def reimburse_expense(self, expense_id: str, remark: str = ""):
        obj = await self.repo.get_expense(uuid.UUID(expense_id))
        if not obj:
            raise ValueError("垫付记录不存在")
        from app.services.vehicle_links import guard
        await guard(self.db, "advance", obj.id)
        if obj.review_status != "approved":
            raise ValueError("请先审核垫付")
        if obj.reimbursement_status != "pending_reimbursement":
            raise ValueError("只能报销待报销状态的记录")

        ledger = await self.repo.get_ledger(obj.ledger_id, lock=True)
        if not ledger:
            raise ValueError("关联台账不存在")
        verify_detail(ledger, "reimbursement_amount")
        obj = await self.repo.update_expense(obj, {
            "reimbursement_status": "reimbursed",
            "reimbursed_at": datetime.now(),
            "reimbursed_by": self._user_id(),
        })
        await self._refresh_cost(ledger, "reimbursement_amount", ledger.reimbursement_amount)
        return self._expense_to_dict(obj)

    def _expense_to_dict(self, e):
        return {
            "id": str(e.id),
            "ledger_id": str(e.ledger_id),
            "ledger_no": e.ledger.ledger_no if e.ledger else None,
            "plate_number": e.ledger.plate_number if e.ledger else None,
            "expense_date": e.expense_date.strftime("%Y-%m-%d") if e.expense_date else None,
            "personnel_id": str(e.personnel_id),
            "name": e.personnel.name if e.personnel else None,
            "expense_type": e.expense_type,
            "amount": float(e.amount),
            "payment_method": e.payment_method,
            "paid_by_personnel": e.paid_by_personnel,
            "receipt_url": e.receipt_url,
            "description": e.description,
            "review_status": e.review_status,
            "reimbursement_status": e.reimbursement_status,
            "reimbursed_at": e.reimbursed_at.isoformat() if e.reimbursed_at else None,
            "created_at": e.created_at.isoformat() if e.created_at else None,
        }

    async def _sum_expenses_for_ledger(self, ledger_id) -> float:
        """汇总台账下所有垫付的费用金额（仅计已审核）"""
        from sqlalchemy import select, func
        from app.models.aerial import AerialPersonnelExpense
        q = select(func.coalesce(func.sum(AerialPersonnelExpense.amount), 0)).where(
            AerialPersonnelExpense.ledger_id == ledger_id, AerialPersonnelExpense.review_status == "approved",
        )
        result = (await self.db.execute(q)).scalar()
        return float(result)

    async def _sum_wages_for_ledger(self, ledger_id) -> float:
        """汇总台账下所有工资金额"""
        from sqlalchemy import select, func
        from app.models.aerial import AerialPersonnelWage
        q = select(func.coalesce(func.sum(AerialPersonnelWage.final_wage_amount), 0)).where(
            AerialPersonnelWage.ledger_id == ledger_id,
        )
        result = (await self.db.execute(q)).scalar()
        return float(result)

    # ── 人员工资 ──────────────────────────────────────────────────────────

    async def list_wages(self, page=1, page_size=20, **filters):
        skip = (page - 1) * page_size
        items, total = await self.repo.list_wages(skip=skip, limit=page_size, **filters)
        return [self._wage_to_dict(w) for w in items], total

    async def create_wage(self, data: dict):
        if not data.get("personnel_id"):
            raise ValueError("人员不能为空")
        data["personnel_id"] = uuid.UUID(data["personnel_id"])
        if data.get("ledger_id"):
            data["ledger_id"] = uuid.UUID(data["ledger_id"])
        else:
            data["ledger_id"] = None

        # 计算最终工资
        final = float(data.get("final_wage_amount", 0) or 0)
        if final == 0:
            base = float(data.get("base_wage", 0) or 0)
            trip = float(data.get("trip_wage", 0) or 0)
            hourly = float(data.get("hourly_wage", 0) or 0)
            commission = float(data.get("commission_amount", 0) or 0)
            allowance = float(data.get("allowance_amount", 0) or 0)
            deduction = float(data.get("deduction_amount", 0) or 0)
            final = base + trip + hourly + commission + allowance - deduction
            data["final_wage_amount"] = max(0, final)

        if data.get("ledger_id"):
            ledger = await self.repo.get_ledger(data["ledger_id"], lock=True)
            if not ledger:
                raise ValueError("关联台账不存在")
            verify_detail(ledger, "personnel_wage_amount")
        obj = await self.repo.create_wage(data)
        if data.get("ledger_id"):
            await self._refresh_cost(ledger, "personnel_wage_amount", await self._sum_wages_for_ledger(obj.ledger_id))

        return self._wage_to_dict(obj)

    async def pay_wage(self, wage_id: str, remark: str = ""):
        obj = await self.repo.get_wage(uuid.UUID(wage_id))
        if not obj:
            raise ValueError("工资记录不存在")
        if obj.personnel and obj.personnel.employee_id:
            raise ValueError("该人员已纳入人事工资，请在人事工资模块核对并发放，避免重复支付")
        obj = await self.repo.update_wage(obj, {
            "payment_status": "paid",
            "paid_at": datetime.now(),
            "paid_by": self._user_id(),
        })
        return self._wage_to_dict(obj)

    def _wage_to_dict(self, w):
        return {
            "id": str(w.id),
            "ledger_id": str(w.ledger_id) if w.ledger_id else None,
            "wage_month": w.wage_month,
            "personnel_id": str(w.personnel_id),
            "name": w.personnel.name if w.personnel else None,
            "employee_id": str(w.personnel.employee_id) if w.personnel and w.personnel.employee_id else None,
            "is_internal_personnel": bool(w.personnel and w.personnel.employee_id),
            "wage_type": w.wage_type,
            "base_wage": float(w.base_wage),
            "trip_wage": float(w.trip_wage),
            "hourly_wage": float(w.hourly_wage),
            "commission_amount": float(w.commission_amount),
            "allowance_amount": float(w.allowance_amount),
            "deduction_amount": float(w.deduction_amount),
            "final_wage_amount": float(w.final_wage_amount),
            "payment_status": w.payment_status,
            "paid_at": w.paid_at.isoformat() if w.paid_at else None,
            "remark": w.remark,
            "created_at": w.created_at.isoformat() if w.created_at else None,
        }

    # ── 车辆费用 ────────────────────────────────────────────────────────────

    async def list_costs(self, page=1, page_size=20, **filters):
        skip = (page - 1) * page_size
        items, total = await self.repo.list_costs(skip=skip, limit=page_size, **filters)
        from app.services.vehicle_links import annotate
        return await annotate(self.db, "aerial", [self._cost_to_dict(c) for c in items]), total

    async def _cost_ledgers(self, old, new, vehicle):
        if old != new and not settings.AERIAL_COST_LINK_ENABLED:
            raise ValueError("作业关联暂未开启")
        ledgers = {}
        # Lock both parents in a deterministic order before moving the expense.
        for key in sorted({old, new} - {None}):
            ledger = await self.repo.get_ledger(key, lock=True)
            if not ledger:
                raise ValueError("关联台账不存在")
            if key == new and ledger.aerial_vehicle_id != vehicle:
                raise ValueError("费用和作业必须属于同一车辆")
            verify_detail(ledger, "vehicle_direct_cost")
            ledgers[key] = ledger
        return ledgers

    async def _refresh_vehicle_costs(self, ledgers):
        from sqlalchemy import func
        from app.models.aerial import AerialVehicleCost
        for key, ledger in ledgers.items():
            total = await self.db.scalar(select(func.sum(AerialVehicleCost.amount)).where(
                AerialVehicleCost.ledger_id == key, AerialVehicleCost.review_status == "approved"
            ))
            await self._refresh_cost(ledger, "vehicle_direct_cost", total or 0)

    def _cost_data(self, data):
        from app.schemas.aerial import AerialVehicleCostCreate
        data = {k: v for k, v in data.items() if k in AerialVehicleCostCreate.model_fields}
        if "amount" in data:
            data["amount"] = money(data["amount"])
            if data["amount"] <= 0:
                raise ValueError("金额必须大于 0")
        for key in ("ledger_id", "handler_id", "payer_id", "aerial_vehicle_id"):
            if key in data:
                data[key] = uuid.UUID(str(data[key])) if data[key] else None
        if isinstance(data.get("cost_date"), str):
            data["cost_date"] = datetime.fromisoformat(data["cost_date"])
        return data

    async def create_cost(self, data: dict):
        data = self._cost_data(data)
        if not all(data.get(k) for k in ("aerial_vehicle_id", "cost_date", "cost_type", "amount")):
            raise ValueError("请填写车辆、日期、费用类型和金额")
        ledgers = await self._cost_ledgers(None, data.get("ledger_id"), data["aerial_vehicle_id"])
        obj = await self.repo.create_cost(data)
        await self._refresh_vehicle_costs(ledgers)
        return self._cost_to_dict(obj)

    async def update_cost(self, cost_id: str, data: dict) -> dict:
        obj = await self.repo.get_cost(uuid.UUID(cost_id))
        if not obj:
            raise ValueError("费用记录不存在")
        from app.services.vehicle_links import guard
        await guard(self.db, "aerial", obj.id)
        data = self._cost_data(data)
        ledgers = await self._cost_ledgers(obj.ledger_id, data.get("ledger_id", obj.ledger_id),
                                           data.get("aerial_vehicle_id", obj.aerial_vehicle_id))
        data.update(review_status="pending", reviewed_at=None, reviewed_by=None)
        obj = await self.repo.update_cost(obj, data)
        await self._refresh_vehicle_costs(ledgers)
        return self._cost_to_dict(obj)

    async def delete_cost(self, cost_id: str) -> dict:
        obj = await self.repo.get_cost(uuid.UUID(cost_id))
        if not obj:
            raise ValueError("费用记录不存在")
        from app.services.vehicle_links import guard
        await guard(self.db, "aerial", obj.id)
        ledgers = await self._cost_ledgers(obj.ledger_id, None, None)
        result = self._cost_to_dict(obj)
        await self.repo.delete_cost(obj)
        await self._refresh_vehicle_costs(ledgers)
        return result

    def _cost_to_dict(self, c):
        return {
            "id": str(c.id),
            "aerial_vehicle_id": str(c.aerial_vehicle_id),
            "plate_number": c.aerial_vehicle.plate_number if c.aerial_vehicle else None,
            "ledger_id": str(c.ledger_id) if c.ledger_id else None,
            "ledger_no": c.ledger.ledger_no if c.ledger else None,
            "cost_date": c.cost_date.strftime("%Y-%m-%d") if c.cost_date else None,
            "cost_type": c.cost_type,
            "amount": float(c.amount),
            "summary": c.summary,
            "handler_id": str(c.handler_id) if c.handler_id else None,
            "payer_id": str(c.payer_id) if c.payer_id else None,
            "payer_name": c.payer.name if c.payer else None,
            "payment_method": c.payment_method,
            "is_personnel_advance": c.is_personnel_advance,
            "need_reimbursement": c.need_reimbursement,
            "receipt_url": c.receipt_url,
            "allocation_type": c.allocation_type,
            "allocation_month": c.allocation_month,
            "review_status": c.review_status,
            "remark": c.remark,
            "created_at": c.created_at.isoformat() if c.created_at else None,
        }

    # ── 安全检查 ────────────────────────────────────────────────────────────

    async def list_safety_checks(self, ledger_id: str, check_type: str = None):
        items = await self.repo.list_safety_checks(ledger_id, check_type)
        return [self._safety_check_to_dict(s) for s in items]

    async def _validate_preflight(self, ledger):
        from datetime import timedelta
        from app.models.aerial import AerialVehicle, AerialSafetyCheck
        from app.models.leave import LeaveRequest

        if ledger.actual_end_time or any(c.check_type == "after_work" for c in ledger.safety_checks):
            raise ValueError("作业已结束，不能追加出车前检查")
        vehicle = await self.db.get(AerialVehicle, ledger.aerial_vehicle_id,
                                    with_for_update=True, populate_existing=True)
        if (not vehicle or vehicle.deleted_at or vehicle.status not in ("available", "in_use")
                or not ledger.plate_number or vehicle.plate_number != ledger.plate_number):
            raise ValueError("车辆已停用、不可用或车牌与台账不符")
        person = await self.db.get(AerialPersonnel, ledger.personnel_id,
                                   with_for_update=True, populate_existing=True)
        await check_dispatch(self.db, AerialPersonnel, ledger.personnel_id, ledger.work_date)
        day = ledger.work_date.date()
        if not person or person.personnel_type not in ("driver", "operator") or not person.license_type:
            raise ValueError("请核对主作业人员及驾驶资格")
        for expiry, label in ((vehicle.inspection_expire_date, "年检"), (vehicle.insurance_expire_date, "保险"),
                              (person.license_expire_date, "驾驶证")):
            if not expiry or expiry.date() < day:
                raise ValueError(f"{label}有效期缺失或已过期")
        if person.employee_id and await self.db.scalar(select(LeaveRequest.id).where(
            LeaveRequest.employee_id == person.employee_id, LeaveRequest.status == "approved",
            LeaveRequest.start_date <= day, LeaveRequest.end_date >= day).limit(1)):
            raise ValueError("作业人员当天已请假")
        start = datetime.combine(day, datetime.min.time())
        L, C = AerialDailyLedger, AerialSafetyCheck
        if await self.db.scalar(select(L.id).where(
            L.id != ledger.id, L.work_date >= start, L.work_date < start + timedelta(days=1),
            or_(L.aerial_vehicle_id == vehicle.id, L.personnel_id == person.id),
            L.actual_end_time.is_(None),
            or_(L.actual_start_time.is_not(None), L.safety_checks.any(and_(
                C.check_type == "before_work", C.check_result == "passed"))),
            ~L.safety_checks.any(C.check_type == "after_work"),
        ).limit(1)):
            raise ValueError("当天车辆或人员仍在其他作业中，请先核实收车情况")

    async def create_safety_check(self, data: dict):
        from app.schemas.aerial import AerialSafetyCheckCreate

        checks = [key for key in AerialSafetyCheckCreate.model_fields if key.endswith("_ok")]
        if any(type(data.get(key)) is not bool for key in checks):
            raise ValueError("请逐项完成安全检查")
        expected = data.get("expected_assignment")
        data = AerialSafetyCheckCreate.model_validate(data).model_dump()
        data["ledger_id"] = uuid.UUID(data["ledger_id"])
        data["checker_id"] = self._user_id()
        ledger = await self.repo.get_ledger(data["ledger_id"], lock=True)
        if not ledger:
            raise ValueError("台账不存在")
        if expected is not None and expected != [
            str(ledger.aerial_vehicle_id), str(ledger.personnel_id), ledger.work_date.date().isoformat(),
            ledger.plate_number,
        ]:
            raise ValueError("台账车辆、人员或日期已变更，请重新打开检查")
        if data["check_type"] not in ("before_work", "after_work"):
            raise ValueError("检查类型无效")
        if not all(data[key] for key in checks):
            data["check_result"] = "failed"
        if data["check_result"] not in ("passed", "failed", "need_attention"):
            raise ValueError("检查结果无效")
        if data["check_result"] != "passed":
            issue = (data.get("issue_description") or "").strip()
            if not issue:
                raise ValueError("请填写异常摘要")
            ledger.abnormal_flag = True
            ledger.abnormal_description = "\n".join(filter(None, (ledger.abnormal_description, issue)))
        elif data["check_type"] == "before_work":
            await self._validate_preflight(ledger)
        obj = await self.repo.create_safety_check(data)
        return self._safety_check_to_dict(obj)

    def _safety_check_to_dict(self, s):
        return {
            "id": str(s.id),
            "ledger_id": str(s.ledger_id),
            "check_type": s.check_type,
            "checker_id": str(s.checker_id) if s.checker_id else None,
            "vehicle_appearance_ok": s.vehicle_appearance_ok,
            "tire_ok": s.tire_ok,
            "brake_ok": s.brake_ok,
            "light_ok": s.light_ok,
            "hydraulic_system_ok": s.hydraulic_system_ok,
            "outriggers_ok": s.outriggers_ok,
            "platform_ok": s.platform_ok,
            "safety_belt_ok": s.safety_belt_ok,
            "warning_equipment_ok": s.warning_equipment_ok,
            "extinguisher_ok": s.extinguisher_ok,
            "documents_ok": s.documents_ok,
            "weather_ok": s.weather_ok,
            "site_risk_ok": s.site_risk_ok,
            "issue_description": s.issue_description,
            "photo_urls": s.photo_urls,
            "check_result": s.check_result,
            "checked_at": s.checked_at.isoformat() if s.checked_at else None,
        }

    # ── 附件 ────────────────────────────────────────────────────────────────

    async def list_attachments(self, ledger_id: str, attachment_type: str = None):
        items = await self.repo.list_attachments(ledger_id, attachment_type)
        return [self._attachment_to_dict(a) for a in items]

    async def create_attachment(self, data: dict):
        data["ledger_id"] = uuid.UUID(data["ledger_id"])
        if data.get("uploaded_by"):
            data["uploaded_by"] = uuid.UUID(data["uploaded_by"])
        else:
            data["uploaded_by"] = self._user_id()
        obj = await self.repo.create_attachment(data)
        return self._attachment_to_dict(obj)

    async def delete_attachment(self, attachment_id: str):
        obj = await self.repo.delete_attachment(uuid.UUID(attachment_id))
        if not obj:
            raise ValueError("附件不存在")
        return {"id": attachment_id, "deleted": True}

    def _attachment_to_dict(self, a):
        return {
            "id": str(a.id),
            "ledger_id": str(a.ledger_id),
            "attachment_type": a.attachment_type,
            "file_url": a.file_url,
            "file_name": a.file_name,
            "uploaded_by": str(a.uploaded_by) if a.uploaded_by else None,
            "uploaded_at": a.uploaded_at.isoformat() if a.uploaded_at else None,
            "remark": a.remark,
        }

    # ── 首页 Dashboard ─────────────────────────────────────────────────────

    async def get_dashboard_overview(self):
        today = date.today()
        today_str = today.strftime("%Y-%m-%d")
        year_month = today.strftime("%Y-%m")

        daily = await self.repo.get_daily_summary(today_str)
        monthly = await self.repo.get_monthly_summary(year_month)

        return {
            "today": daily,
            "monthly": monthly,
        }

    async def get_today_ledgers(self):
        today_str = date.today().strftime("%Y-%m-%d")
        items, _ = await self.repo.list_ledgers(date_from=today_str, date_to=today_str, limit=None)
        return [self._ledger_to_dict(l) for l in items]

    async def get_reminders(self):
        from datetime import timedelta
        now = datetime.now()
        soon = now + timedelta(days=30)

        vehicles, _ = await self.repo.list_vehicles(limit=100)
        reminders = []
        for v in vehicles:
            if v.insurance_expire_date and v.insurance_expire_date <= soon:
                days = (v.insurance_expire_date - now).days
                reminders.append({"type": "insurance", "vehicle": v.vehicle_name, "plate": v.plate_number, "expire_date": v.insurance_expire_date.strftime("%Y-%m-%d"), "days_left": days, "urgent": days <= 7})
            if v.inspection_expire_date and v.inspection_expire_date <= soon:
                days = (v.inspection_expire_date - now).days
                reminders.append({"type": "inspection", "vehicle": v.vehicle_name, "plate": v.plate_number, "expire_date": v.inspection_expire_date.strftime("%Y-%m-%d"), "days_left": days, "urgent": days <= 7})
            if v.maintenance_due_date and v.maintenance_due_date <= soon:
                days = (v.maintenance_due_date - now).days
                reminders.append({"type": "maintenance", "vehicle": v.vehicle_name, "plate": v.plate_number, "due_date": v.maintenance_due_date.strftime("%Y-%m-%d"), "days_left": days, "urgent": days <= 7})
        return sorted(reminders, key=lambda r: r["days_left"])

    # ── 报表 ────────────────────────────────────────────────────────────────

    async def get_report_daily(self, date_str: str):
        summary = await self.repo.get_daily_summary(date_str)
        items, _ = await self.repo.list_ledgers(date_from=date_str, date_to=date_str, limit=None)
        summary["ledgers"] = [self._ledger_to_dict(l) for l in items]
        return summary

    async def get_report_monthly(self, year_month: str):
        summary = await self.repo.get_monthly_summary(year_month)
        avg_trip_revenue = summary["receivable"] / summary["trip_count"] if summary["trip_count"] else 0
        avg_trip_cost = (summary["wages"] + summary["reimbursements"] + summary["vehicle_costs"]) / summary["trip_count"] if summary["trip_count"] else 0
        avg_trip_profit = summary["gross_profit"] / summary["trip_count"] if summary["trip_count"] else 0
        summary["avg_trip_revenue"] = round(avg_trip_revenue, 2)
        summary["avg_trip_cost"] = round(avg_trip_cost, 2)
        summary["avg_trip_profit"] = round(avg_trip_profit, 2)
        return summary

    async def get_report_receivables(self, page=1, page_size=20, **filters):
        items, total, total_unpaid = await self.repo.get_unpaid_ledgers((page - 1) * page_size, page_size, **filters)
        ledgers = [self._ledger_to_dict(l) for l in items]
        return {"items": ledgers, "total": total, "total_unpaid": total_unpaid}

    async def get_report_reimbursements(self, page=1, page_size=20):
        pending_reimb, pr_total = await self.repo.get_pending_reimbursements((page - 1) * page_size, page_size)
        return {
            "pending_reimbursement": [self._expense_to_dict(e) for e in pending_reimb],
            "pending_reimbursement_total": pr_total,
        }

    async def get_report_costs(self, year_month: str = None):
        return await self.repo.get_cost_by_type(year_month)

    async def get_report_personnel_summary(self, year_month: str):
        return await self.repo.get_personnel_summary(year_month)

    # ── 高空作业考勤 ─────────────────────────────────────────────────────────

    async def list_attendance(self, page=1, page_size=1000, **filters):
        skip = (page - 1) * page_size
        items, total = await self.repo.list_attendance(skip=skip, limit=page_size, **filters)
        return [self._attendance_to_dict(a) for a in items], total

    async def create_attendance(self, data: dict):
        clean = self._clean_attendance_data(data)
        entity_id = clean.get("vehicle_id") or clean.get("personnel_id")
        existing = await self.repo.get_attendance_by_key(clean["target_type"], entity_id, clean["att_date"])
        if existing:
            raise ValueError("该对象当日已有考勤记录，请直接编辑")
        obj = await self.repo.create_attendance(clean)
        return self._attendance_to_dict(obj)

    async def update_attendance(self, attendance_id: str, data: dict):
        obj = await self.repo.get_attendance(uuid.UUID(attendance_id))
        if not obj:
            raise ValueError("考勤记录不存在")
        clean = self._clean_attendance_data(data, partial=True)
        obj = await self.repo.update_attendance(obj, clean)
        return self._attendance_to_dict(obj)

    async def delete_attendance(self, attendance_id: str) -> dict:
        obj = await self.repo.get_attendance(uuid.UUID(attendance_id))
        if not obj:
            raise ValueError("考勤记录不存在")
        await self.repo.delete_attendance(obj)
        return {"id": str(attendance_id)}

    def _attendance_to_dict(self, a):
        return {
            "id": str(a.id),
            "att_date": a.att_date.strftime("%Y-%m-%d") if a.att_date else None,
            "target_type": a.target_type,
            "vehicle_id": str(a.vehicle_id) if a.vehicle_id else None,
            "personnel_id": str(a.personnel_id) if a.personnel_id else None,
            "status": a.status,
            "check_in_time": a.check_in_time.isoformat() if a.check_in_time else None,
            "check_out_time": a.check_out_time.isoformat() if a.check_out_time else None,
            "overtime_hours": float(a.overtime_hours) if a.overtime_hours else 0,
            "remark": a.remark,
            "source": a.source,
            "created_at": a.created_at.isoformat() if a.created_at else None,
            "updated_at": a.updated_at.isoformat() if a.updated_at else None,
        }

    def _clean_attendance_data(self, data: dict, partial=False):
        _ALLOWED_STATUS = {"present", "half_day", "overtime", "absent", "maintenance"}
        clean = {}
        if data.get("att_date"):
            clean["att_date"] = data["att_date"] if isinstance(data["att_date"], date) else date.fromisoformat(str(data["att_date"])[:10])
        target_type = data.get("target_type", "personnel")
        if target_type not in ("vehicle", "personnel"):
            raise ValueError("target_type 只能是 vehicle/personnel")
        if "target_type" in data or not partial:
            clean["target_type"] = target_type
        if data.get("vehicle_id"):
            clean["vehicle_id"] = uuid.UUID(str(data["vehicle_id"]))
        if data.get("personnel_id"):
            clean["personnel_id"] = uuid.UUID(str(data["personnel_id"]))
        for f in ("status", "remark", "source"):
            if f in data:
                clean[f] = data[f]
        if "status" in clean and clean["status"] not in _ALLOWED_STATUS:
            raise ValueError("无效的出勤状态")
        if data.get("check_in_time"):
            clean["check_in_time"] = data["check_in_time"] if isinstance(data["check_in_time"], datetime) else datetime.fromisoformat(str(data["check_in_time"]).replace("Z", "+00:00"))
        if data.get("check_out_time"):
            clean["check_out_time"] = data["check_out_time"] if isinstance(data["check_out_time"], datetime) else datetime.fromisoformat(str(data["check_out_time"]).replace("Z", "+00:00"))
        if data.get("overtime_hours") is not None:
            clean["overtime_hours"] = float(data["overtime_hours"])
        return clean

    # ── 人员附件 ─────────────────────────────────────────────────────────────

    async def save_upload_file(self, file):
        """把上传文件落盘到 {LOCAL_UPLOAD_DIR}/{YYYYMM}/uuid.ext，返回 /uploads/ 相对路径。"""
        upload_dir = settings.LOCAL_UPLOAD_DIR
        date_dir = datetime.now().strftime("%Y%m")
        dest_dir = os.path.join(upload_dir, date_dir)
        os.makedirs(dest_dir, exist_ok=True)
        ext = file.filename.rsplit(".", 1)[1] if file.filename and "." in file.filename else ""
        fn = f"{uuid.uuid4().hex}.{ext}"
        fp = os.path.join(dest_dir, fn)
        content = await read_upload(file)
        from app.core.file_security import validate_attachment_content
        validate_attachment_content(file.filename, content)
        with open(fp, "wb") as f:
            f.write(content)
        if self.current_user is not None:
            from app.services.file_access_service import register_upload
            await register_upload(self.db, fp, self.current_user, "aerial:read")
        return {
            "file_url": f"/uploads/{date_dir}/{fn}",
            "file_name": file.filename or fn,
            "file_size": len(content),
        }

    async def list_personnel_attachments(self, personnel_id: str, attachment_type: str = None):
        items = await self.repo.list_personnel_attachments(personnel_id, attachment_type)
        return [self._personnel_attachment_to_dict(a) for a in items]

    async def create_personnel_attachment(self, personnel_id: str, file, attachment_type: str = "other", remark: str = ""):
        obj = await self.repo.get_personnel(uuid.UUID(personnel_id))
        if not obj:
            raise ValueError("人员不存在")
        saved = await self.save_upload_file(file)
        data = {
            "personnel_id": uuid.UUID(personnel_id),
            "attachment_type": attachment_type or "other",
            "file_url": saved["file_url"],
            "file_name": saved["file_name"],
            "remark": remark or None,
            "uploaded_by": self._user_id(),
        }
        att = await self.repo.create_personnel_attachment(data)
        return self._personnel_attachment_to_dict(att)

    async def delete_personnel_attachment(self, attachment_id: str) -> dict:
        obj = await self.repo.delete_personnel_attachment(uuid.UUID(attachment_id))
        if not obj:
            raise ValueError("附件不存在")
        return {"id": attachment_id, "deleted": True}

    def _personnel_attachment_to_dict(self, a):
        return {
            "id": str(a.id),
            "personnel_id": str(a.personnel_id),
            "attachment_type": a.attachment_type,
            "file_url": a.file_url,
            "file_name": a.file_name,
            "uploaded_by": str(a.uploaded_by) if a.uploaded_by else None,
            "uploaded_at": a.uploaded_at.isoformat() if a.uploaded_at else None,
            "remark": a.remark,
        }

    # ── 车辆附件 ─────────────────────────────────────────────────────────────

    async def list_vehicle_attachments(self, vehicle_id: str, attachment_type: str = None):
        items = await self.repo.list_vehicle_attachments(vehicle_id, attachment_type)
        return [self._vehicle_attachment_to_dict(a) for a in items]

    async def create_vehicle_attachment(self, vehicle_id: str, file, attachment_type: str = "other", remark: str = ""):
        obj = await self.repo.get_vehicle(uuid.UUID(vehicle_id))
        if not obj:
            raise ValueError("车辆不存在")
        saved = await self.save_upload_file(file)
        data = {
            "vehicle_id": uuid.UUID(vehicle_id),
            "attachment_type": attachment_type or "other",
            "file_url": saved["file_url"],
            "file_name": saved["file_name"],
            "remark": remark or None,
            "uploaded_by": self._user_id(),
        }
        att = await self.repo.create_vehicle_attachment(data)
        return self._vehicle_attachment_to_dict(att)

    async def delete_vehicle_attachment(self, attachment_id: str) -> dict:
        obj = await self.repo.delete_vehicle_attachment(uuid.UUID(attachment_id))
        if not obj:
            raise ValueError("附件不存在")
        return {"id": attachment_id, "deleted": True}

    # ── 保险/年检到期提醒 ────────────────────────────────────────────────────

    async def list_vehicles_expiring(self, days: int = 30):
        """保险/年检在 N 天内到期或已过期的车辆，附 days_left 与 urgency。"""
        vehicles = await self.repo.list_expiring_vehicles(days)
        now = datetime.now().date()
        result = []
        for v in vehicles:
            item = {
                "vehicle_id": str(v.id),
                "plate_number": v.plate_number,
                "vehicle_name": v.vehicle_name,
                "insurance_expire_date": None,
                "insurance_days_left": None,
                "insurance_urgency": None,
                "inspection_expire_date": None,
                "inspection_days_left": None,
                "inspection_urgency": None,
            }
            for field in ("insurance", "inspection"):
                d = getattr(v, f"{field}_expire_date")
                if d:
                    days_left = (d.date() - now).days
                    if days_left <= days:
                        if days_left < 0:
                            urgency = "expired"
                        elif days_left <= 7:
                            urgency = "urgent"
                        else:
                            urgency = "warning"
                        item[f"{field}_expire_date"] = d.isoformat()[:10]
                        item[f"{field}_days_left"] = days_left
                        item[f"{field}_urgency"] = urgency
            result.append(item)
        return result

    async def check_expiry_notifications(self, days: int = 30, user_id=None) -> dict:
        """为当前用户创建保险/年检到期提醒通知；已存在未读同 key 通知则跳过。"""
        from app.services.notification_service import NotificationService

        user_id = user_id or (self.current_user.id if self.current_user else None)
        if not user_id:
            return {"created": 0, "total": 0}
        items = await self.list_vehicles_expiring(days)
        nsvc = NotificationService(self.db)
        created = 0
        for it in items:
            for field in ("insurance", "inspection"):
                urgency = it.get(f"{field}_urgency")
                if not urgency:
                    continue
                days_left = it[f"{field}_days_left"]
                date_str = it[f"{field}_expire_date"]
                label = "保险" if field == "insurance" else "年检"
                if days_left < 0:
                    detail = f"已于 {date_str} 到期，已过期 {abs(days_left)} 天"
                else:
                    detail = f"将于 {date_str} 到期，还剩 {days_left} 天"
                link = f"/aerial-vehicles?reminder={field}&vehicle={it['vehicle_id']}"
                existing = (await self.db.execute(
                    select(Notification).where(
                        Notification.user_id == user_id,
                        Notification.type == "aerial_expiry",
                        Notification.link == link,
                        Notification.is_read == False,
                    )
                )).scalar_one_or_none()
                if existing:
                    continue
                await nsvc.create_system_notification(
                    user_id=user_id,
                    type_="aerial_expiry",
                    title="高空车保险/年检到期提醒",
                    content=f"{it['plate_number']} {it['vehicle_name']} 的{label}{detail}",
                    link=link,
                )
                created += 1
        return {"created": created, "total": len(items)}

    def _vehicle_attachment_to_dict(self, a):
        return {
            "id": str(a.id),
            "vehicle_id": str(a.vehicle_id),
            "attachment_type": a.attachment_type,
            "file_url": a.file_url,
            "file_name": a.file_name,
            "uploaded_by": str(a.uploaded_by) if a.uploaded_by else None,
            "uploaded_at": a.uploaded_at.isoformat() if a.uploaded_at else None,
            "remark": a.remark,
        }
