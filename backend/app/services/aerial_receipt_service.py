"""Match existing cash income to aerial settlements without posting cash twice."""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, time
from decimal import Decimal
from uuid import UUID

from sqlalchemy import func, select

from app.models.aerial import (
    AerialDailyLedger,
    AerialLedgerSettlement,
    AerialReceiptMatch,
    AerialReceiptRefund,
)
from app.models.bank_ledger import BankLedgerEntry
from app.models.company_account import CompanyAccount
from app.models.payment import Payment
from app.services.aerial_service import AerialService
from app.services.bank_ledger_service import BankLedgerService
from app.services.bank_receipt_service import BankReceiptService

CENT = Decimal("0.01")
ZERO = Decimal("0.00")
MATCH_ACTIVE = AerialReceiptMatch.status == "active"


class AerialReceiptService:
    def __init__(self, db, current_user=None):
        self.db = db
        self.current_user = current_user

    def _actor_id(self):
        return getattr(self.current_user, "id", None)

    @staticmethod
    def _money(value) -> Decimal:
        amount = Decimal(str(value or 0))
        rounded = amount.quantize(CENT)
        if amount != rounded:
            raise ValueError("金额最多保留两位小数")
        return rounded

    @staticmethod
    def _version(snapshot: dict) -> str:
        content = json.dumps(snapshot, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
        return hashlib.sha256(content.encode()).hexdigest()

    async def list_sources(self, *, keyword: str | None = None, date_from=None, date_to=None, entry_id: UUID | None = None, limit=100):
        if date_from and date_to and date_from > date_to:
            raise ValueError("开始日期不能晚于结束日期")
        limit = max(1, min(int(limit), 200))
        used = (
            select(
                AerialReceiptMatch.bank_entry_id.label("bank_entry_id"),
                func.coalesce(func.sum(AerialReceiptMatch.amount), 0).label("used_amount"),
            )
            .where(MATCH_ACTIVE)
            .group_by(AerialReceiptMatch.bank_entry_id)
            .subquery()
        )
        query = (
            select(BankLedgerEntry, CompanyAccount, used.c.used_amount)
            .join(CompanyAccount, CompanyAccount.id == BankLedgerEntry.account_id)
            .outerjoin(used, used.c.bank_entry_id == BankLedgerEntry.id)
            .where(
                BankLedgerEntry.entry_type == "manual",
                BankLedgerEntry.direction == "income",
                ~BankReceiptService._requires_review(BankLedgerEntry.id),
                ~select(Payment.id).where(Payment.bank_ledger_entry_id == BankLedgerEntry.id,
                                          Payment.active(), Payment.record_type == "receipt").exists(),
            )
        )
        if date_from:
            query = query.where(BankLedgerEntry.entry_date >= date_from)
        if date_to:
            query = query.where(BankLedgerEntry.entry_date <= date_to)
        if entry_id:
            query = query.where(BankLedgerEntry.id == entry_id)
        if keyword and keyword.strip():
            pattern = f"%{keyword.strip()}%"
            query = query.where(
                BankLedgerEntry.counterparty_name.ilike(pattern)
                | BankLedgerEntry.summary.ilike(pattern)
                | BankLedgerEntry.category.ilike(pattern)
            )
        rows = (
            await self.db.execute(
                query.order_by(BankLedgerEntry.entry_date.desc(), BankLedgerEntry.created_at.desc())
                .limit(limit)
            )
        ).all()
        results = []
        for entry, account, used_amount in rows:
            used_amount = self._money(used_amount)
            available = self._money(entry.amount) - used_amount
            if available <= ZERO:
                continue
            payment = await self.db.scalar(
                select(Payment)
                .where(
                    Payment.bank_ledger_entry_id == entry.id,
                    Payment.record_type == "receipt",
                    Payment.active(),
                )
                .limit(1)
            )
            results.append(
                {
                    "id": str(entry.id),
                    "entry_date": entry.entry_date.isoformat(),
                    "amount": str(self._money(entry.amount)),
                    "matched_amount": str(used_amount),
                    "available_amount": str(available),
                    "category": entry.category,
                    "counterparty_name": entry.counterparty_name,
                    "summary": entry.summary,
                    "account_name": account.name,
                    "account_type": account.account_type,
                    "order_id": str(entry.order_id) if entry.order_id else None,
                    "payment_id": str(payment.id) if payment else None,
                    "payment_no": payment.payment_no if payment else None,
                    "payment_method": payment.payment_method if payment else None,
                }
            )
        return results

    async def _check_receipts(self, ledgers):
        settlement = AerialLedgerSettlement
        totals = dict((await self.db.execute(
            select(settlement.ledger_id, func.sum(settlement.amount))
            .where(settlement.ledger_id.in_(ledgers), settlement.is_voided.is_(False))
            .group_by(settlement.ledger_id)
        )).all())
        for key, ledger in ledgers.items():
            received = self._money(ledger.received_amount)
            if received < ZERO or received < self._money(totals.get(key, ZERO)):
                raise ValueError("作业实收小于有效结算合计，请先核对")

    async def _check_match_source(self, entry, ledger, match, settlement):
        if (entry.entry_type != "manual" or entry.direction != "income"
                or match.bank_entry_id != entry.id or match.ledger_id != ledger.id
                or settlement.ledger_id != ledger.id or settlement.id != match.settlement_id
                or settlement.is_voided or self._money(match.amount) <= ZERO):
            raise ValueError("收款流水、作业与结算来源不一致，请先核对")
        used = await self.db.scalar(select(func.sum(AerialReceiptMatch.amount)).where(
            AerialReceiptMatch.bank_entry_id == entry.id, MATCH_ACTIVE))
        if self._money(used) > self._money(entry.amount):
            raise ValueError("累计分配已超过银行实收，请先核对")
        await self._check_receipts({ledger.id: ledger})

    async def _build_preview(self, bank_entry_id: UUID, allocations: list[dict], *, lock=False) -> dict:
        statement = select(BankLedgerEntry).where(
            BankLedgerEntry.id == bank_entry_id,
            BankLedgerEntry.entry_type == "manual",
            BankLedgerEntry.direction == "income",
        )
        if lock:
            statement = statement.with_for_update()
        entry = await self.db.scalar(statement)
        if entry is None:
            raise ValueError("银行收入流水不存在或不是手工收入")
        if not allocations or len(allocations) > 50:
            raise ValueError("一次需提交1至50条作业分配")

        normalized = []
        seen_ledgers = set()
        for item in allocations:
            ledger_id = UUID(str(item["ledger_id"]))
            if ledger_id in seen_ledgers:
                raise ValueError("同一请求中每条作业只能分配一次")
            seen_ledgers.add(ledger_id)
            amount = self._money(item.get("amount"))
            if amount <= ZERO:
                raise ValueError("分配金额必须大于0")
            settlement_id = UUID(str(item["settlement_id"])) if item.get("settlement_id") else None
            normalized.append({"ledger_id": ledger_id, "amount": amount, "settlement_id": settlement_id})

        ledger_query = select(AerialDailyLedger).where(AerialDailyLedger.id.in_(seen_ledgers)).order_by(AerialDailyLedger.id)
        if lock:
            ledger_query = ledger_query.with_for_update()
        ledgers = {row.id: row for row in (await self.db.execute(ledger_query)).scalars().all()}
        if set(ledgers) != seen_ledgers:
            raise ValueError("部分高空作业台账不存在")

        await self._check_receipts(ledgers)
        settlement_ids = {line["settlement_id"] for line in normalized if line["settlement_id"]}
        settlements = {}
        if settlement_ids:
            settlement_query = select(AerialLedgerSettlement).where(
                AerialLedgerSettlement.id.in_(settlement_ids)
            ).order_by(AerialLedgerSettlement.id)
            if lock:
                settlement_query = settlement_query.with_for_update()
            settlements = {row.id: row for row in (await self.db.execute(settlement_query)).scalars().all()}
            if set(settlements) != settlement_ids:
                raise ValueError("部分已有结算明细不存在")

        source_used = self._money(
            await self.db.scalar(
                select(func.coalesce(func.sum(AerialReceiptMatch.amount), 0)).where(
                    AerialReceiptMatch.bank_entry_id == entry.id,
                    MATCH_ACTIVE,
                )
            )
        )
        cash_available = self._money(entry.amount) - source_used
        total_requested = sum((line["amount"] for line in normalized), ZERO)
        if total_requested > cash_available:
            raise ValueError(f"银行流水可匹配余额仅为 {cash_available:.2f} 元")

        settlement_used = {}
        if settlement_ids:
            settlement_sums = (
                await self.db.execute(
                    select(
                        AerialReceiptMatch.settlement_id,
                        func.coalesce(func.sum(AerialReceiptMatch.amount), 0),
                    )
                    .where(
                        AerialReceiptMatch.settlement_id.in_(settlement_ids),
                        MATCH_ACTIVE,
                    )
                    .group_by(AerialReceiptMatch.settlement_id)
                )
            ).all()
            settlement_used = {key: self._money(value) for key, value in settlement_sums}

        line_previews = []
        snapshot_lines = []
        for line in normalized:
            ledger = ledgers[line["ledger_id"]]
            if ledger.settlement_type in ("free", "included_in_order") or ledger.payment_status in ("free", "included_in_order"):
                raise ValueError(f"作业 {ledger.ledger_no} 为免费或并入订单，不允许单独匹配收款")
            amount = line["amount"]
            settlement = settlements.get(line["settlement_id"]) if line["settlement_id"] else None
            if settlement:
                if settlement.ledger_id != ledger.id or settlement.is_voided:
                    raise ValueError(f"结算明细与作业 {ledger.ledger_no} 不一致或已冲回")
                remaining = self._money(settlement.amount) - settlement_used.get(settlement.id, ZERO)
                mode = "linked_settlement"
            else:
                remaining = self._money(ledger.final_amount) - self._money(ledger.received_amount)
                mode = "created_settlement"
            if amount > remaining:
                raise ValueError(f"作业 {ledger.ledger_no} 可匹配余额仅为 {remaining:.2f} 元")
            line_previews.append(
                {
                    "ledger_id": str(ledger.id),
                    "ledger_no": ledger.ledger_no,
                    "work_date": ledger.work_date.date().isoformat() if isinstance(ledger.work_date, datetime) else ledger.work_date.isoformat(),
                    "customer_name": ledger.customer_name,
                    "amount": str(amount),
                    "target_available": str(remaining),
                    "remaining_after": str(remaining - amount),
                    "settlement_id": str(settlement.id) if settlement else None,
                    "mode": mode,
                }
            )
            snapshot_lines.append(
                {
                    "ledger_id": str(ledger.id),
                    "ledger_no": ledger.ledger_no,
                    "ledger_updated_at": ledger.updated_at.isoformat() if ledger.updated_at else None,
                    "final_amount": str(self._money(ledger.final_amount)),
                    "received_amount": str(self._money(ledger.received_amount)),
                    "settlement_id": str(settlement.id) if settlement else None,
                    "settlement_amount": str(self._money(settlement.amount)) if settlement else None,
                    "settlement_used": str(settlement_used.get(settlement.id, ZERO)) if settlement else None,
                    "amount": str(amount),
                }
            )

        payment = await self.db.scalar(
            select(Payment).where(
                Payment.bank_ledger_entry_id == entry.id,
                Payment.record_type == "receipt",
                Payment.active(),
            ).limit(1)
        )
        if payment or await self.db.scalar(select(BankReceiptService._requires_review(entry.id))):
            raise ValueError("流水已用于普通收款或存在待核对的历史分配，不能重复核销")
        snapshot = {
            "entry_id": str(entry.id),
            "entry_amount": str(self._money(entry.amount)),
            "entry_date": entry.entry_date.isoformat(),
            "entry_category": entry.category,
            "entry_updated_at": entry.updated_at.isoformat() if entry.updated_at else None,
            "source_used": str(source_used),
            "payment_id": str(payment.id) if payment else None,
            "lines": sorted(snapshot_lines, key=lambda row: row["ledger_id"]),
        }
        return {
            "entry": entry,
            "payment": payment,
            "ledgers": ledgers,
            "settlements": settlements,
            "normalized": normalized,
            "source_used": source_used,
            "cash_available": cash_available,
            "total_requested": total_requested,
            "cash_remaining_after": cash_available - total_requested,
            "lines": line_previews,
            "version": self._version(snapshot),
        }

    @staticmethod
    def _public_preview(data: dict) -> dict:
        entry = data["entry"]
        payment = data["payment"]
        return {
            "bank_entry": {
                "id": str(entry.id),
                "entry_date": entry.entry_date.isoformat(),
                "amount": str(AerialReceiptService._money(entry.amount)),
                "matched_amount": str(data["source_used"]),
                "available_amount": str(data["cash_available"]),
                "category": entry.category,
                "counterparty_name": entry.counterparty_name,
                "summary": entry.summary,
                "order_id": str(entry.order_id) if entry.order_id else None,
                "payment_no": payment.payment_no if payment else None,
            },
            "allocations": data["lines"],
            "total_requested": str(data["total_requested"]),
            "cash_remaining_after": str(data["cash_remaining_after"]),
            "version": data["version"],
            "warning": "此操作只关联已有银行流水，不会新增或修改现金流水。文本订单号不会自动视为高空作业收款依据。",
        }

    async def preview(self, bank_entry_id: UUID, allocations: list[dict]) -> dict:
        return self._public_preview(await self._build_preview(bank_entry_id, allocations))

    async def _validate_receipt_account(self, account_id: UUID, entry_date, *, lock=False):
        bank = BankLedgerService(self.db, self.current_user)
        account = await bank._account(account_id, lock=lock)
        if not account.is_active:
            raise ValueError("已停用账户不能登记新流水")
        opening = await self.db.scalar(
            select(BankLedgerEntry).where(
                BankLedgerEntry.account_id == account_id,
                BankLedgerEntry.entry_type == "opening_balance",
            )
        )
        if opening is None:
            raise ValueError("请先设置该账户的期初余额")
        if entry_date > bank._today():
            raise ValueError("流水日期不能晚于今天")
        if entry_date < opening.entry_date:
            raise ValueError("流水日期不能早于期初日期")
        return account, opening

    async def _new_receipt_preview(self, account_id: UUID, entry_date, amount, allocations, *, lock=False):
        amount = self._money(amount)
        if amount <= ZERO:
            raise ValueError("收款金额必须大于0")
        account, opening = await self._validate_receipt_account(account_id, entry_date, lock=lock)
        if not allocations or len(allocations) > 50:
            raise ValueError("一次需提交1至50条作业分配")

        normalized = []
        seen = set()
        for item in allocations:
            if item.get("settlement_id"):
                raise ValueError("新收款不能关联既有结算；请使用关联已有收入流程")
            ledger_id = UUID(str(item["ledger_id"]))
            if ledger_id in seen:
                raise ValueError("同一请求中每条作业只能分配一次")
            seen.add(ledger_id)
            line_amount = self._money(item.get("amount"))
            if line_amount <= ZERO:
                raise ValueError("分配金额必须大于0")
            normalized.append({"ledger_id": ledger_id, "amount": line_amount})
        total = sum((item["amount"] for item in normalized), ZERO)
        if total != amount:
            raise ValueError("新收款金额必须与作业分配金额合计一致")

        query = select(AerialDailyLedger).where(AerialDailyLedger.id.in_(seen)).order_by(AerialDailyLedger.id)
        if lock:
            query = query.with_for_update()
        ledgers = {row.id: row for row in (await self.db.execute(query)).scalars().all()}
        if set(ledgers) != seen:
            raise ValueError("部分高空作业台账不存在")
        lines = []
        snapshot_lines = []
        for item in normalized:
            ledger = ledgers[item["ledger_id"]]
            if ledger.settlement_type in ("free", "included_in_order") or ledger.payment_status in ("free", "included_in_order"):
                raise ValueError(f"作业 {ledger.ledger_no} 为免费或并入订单，不允许单独收款")
            available = self._money(ledger.final_amount) - self._money(ledger.received_amount)
            if item["amount"] > available:
                raise ValueError(f"作业 {ledger.ledger_no} 可收金额仅为 {available:.2f} 元")
            lines.append({
                "ledger_id": str(ledger.id),
                "ledger_no": ledger.ledger_no,
                "work_date": ledger.work_date.date().isoformat() if isinstance(ledger.work_date, datetime) else ledger.work_date.isoformat(),
                "customer_name": ledger.customer_name,
                "amount": str(item["amount"]),
                "target_available": str(available),
                "remaining_after": str(available - item["amount"]),
                "settlement_id": None,
                "mode": "created_settlement",
            })
            snapshot_lines.append({
                "ledger_id": str(ledger.id),
                "ledger_no": ledger.ledger_no,
                "ledger_updated_at": ledger.updated_at.isoformat() if ledger.updated_at else None,
                "final_amount": str(self._money(ledger.final_amount)),
                "received_amount": str(self._money(ledger.received_amount)),
                "amount": str(item["amount"]),
            })
        return {
            "account": account,
            "opening": opening,
            "ledgers": ledgers,
            "normalized": normalized,
            "amount": amount,
            "lines": lines,
            "version": self._version({
                "account_id": str(account_id),
                "entry_date": entry_date.isoformat(),
                "opening_date": opening.entry_date.isoformat(),
                "amount": str(amount),
                "lines": sorted(snapshot_lines, key=lambda row: row["ledger_id"]),
            }),
        }

    async def preview_new_receipt(self, account_id: UUID, entry_date, amount, allocations) -> dict:
        data = await self._new_receipt_preview(account_id, entry_date, amount, allocations)
        return {
            "bank_entry": {
                "id": None,
                "entry_date": entry_date.isoformat(),
                "amount": str(data["amount"]),
                "matched_amount": "0.00",
                "available_amount": str(data["amount"]),
                "category": "主营业务收入",
                "counterparty_name": None,
                "summary": "高空作业收款",
                "order_id": None,
                "payment_no": None,
                "account_name": data["account"].name,
            },
            "allocations": data["lines"],
            "total_requested": str(data["amount"]),
            "cash_remaining_after": "0.00",
            "version": data["version"],
            "warning": "确认后会在所选账户新增一笔收入，并在同一事务内生成作业结算和核销记录。",
        }

    async def create_new_receipt(
        self,
        *,
        account_id: UUID,
        entry_date,
        amount,
        allocations: list[dict],
        request_id: UUID,
        version: str,
        reason: str,
        counterparty_name: str | None = None,
        summary: str = "高空作业收款",
    ) -> dict:
        reason = (reason or "").strip()
        summary = (summary or "").strip()
        counterparty_name = (counterparty_name or "").strip() or None
        if not reason or len(reason) > 500:
            raise ValueError("请填写不超过500字的核销依据")
        if not summary or len(summary) > 255:
            raise ValueError("请填写不超过255字的银行流水摘要")
        prior = (
            await self.db.execute(
                select(AerialReceiptMatch)
                .where(AerialReceiptMatch.request_id == request_id)
                .order_by(AerialReceiptMatch.ledger_id)
            )
        ).scalars().all()
        bank_service = BankLedgerService(self.db, self.current_user)
        if prior:
            entry = await self.db.get(BankLedgerEntry, prior[0].bank_entry_id)
            if (
                entry is None
                or entry.account_id != account_id
                or entry.entry_type != "manual"
                or entry.direction != "income"
                or entry.entry_date != entry_date
                or self._money(entry.amount) != self._money(amount)
                or entry.counterparty_name != counterparty_name
                or entry.summary != summary
            ):
                raise ValueError("请求编号已用于不同的银行收款")
            result = await self.match(
                entry.id, allocations, request_id=request_id, version="", reason=reason
            )
            return {"bank_entry_id": str(entry.id), **result}

        preview = await self._new_receipt_preview(account_id, entry_date, amount, allocations, lock=True)
        if preview["version"] != version:
            raise ValueError("账户或作业数据已变化，请重新预览")
        entry, created = await bank_service.create_entry(
            account_id,
            {
                "request_id": request_id,
                "entry_date": entry_date,
                "direction": "income",
                "amount": self._money(amount),
                "summary": summary,
                "counterparty_name": counterparty_name,
                "category": "主营业务收入",
            },
            self._actor_id(),
        )
        if (
            entry.entry_type != "manual"
            or entry.direction != "income"
            or entry.entry_date != entry_date
            or self._money(entry.amount) != self._money(amount)
            or entry.counterparty_name != counterparty_name
            or entry.summary != summary
        ):
            raise ValueError("请求编号已用于不同的银行收款")
        cash_preview = await self.preview(entry.id, allocations)
        result = await self.match(
            entry.id,
            allocations,
            request_id=request_id,
            version=cash_preview["version"],
            reason=reason,
        )
        return {"bank_entry_id": str(entry.id), "bank_entry_created": created, **result}

    async def _refund_preview(
        self,
        match_id: UUID,
        account_id: UUID,
        entry_date,
        amount,
        *,
        lock=False,
    ) -> dict:
        amount = self._money(amount)
        if amount <= ZERO:
            raise ValueError("退款金额必须大于0")
        account, opening = await self._validate_receipt_account(account_id, entry_date, lock=lock)
        initial = await self.db.scalar(select(AerialReceiptMatch).where(AerialReceiptMatch.id == match_id))
        if initial is None:
            raise ValueError("原收款匹配不存在")
        entry_query = select(BankLedgerEntry).where(BankLedgerEntry.id == initial.bank_entry_id)
        ledger_query = select(AerialDailyLedger).where(AerialDailyLedger.id == initial.ledger_id)
        match_query = select(AerialReceiptMatch).where(AerialReceiptMatch.id == match_id)
        settlement_query = select(AerialLedgerSettlement).where(AerialLedgerSettlement.id == initial.settlement_id)
        if lock:
            entry_query = entry_query.with_for_update()
            ledger_query = ledger_query.with_for_update()
            match_query = match_query.with_for_update().execution_options(populate_existing=True)
            settlement_query = settlement_query.with_for_update()
        original_entry = await self.db.scalar(entry_query)
        ledger = await self.db.scalar(ledger_query)
        match = await self.db.scalar(match_query)
        settlement = await self.db.scalar(settlement_query)
        if (
            original_entry is None
            or original_entry.entry_type != "manual"
            or original_entry.direction != "income"
            or ledger is None
            or match is None
            or match.status != "active"
            or settlement is None
            or settlement.is_voided
        ):
            raise ValueError("原收款或结算已失效，无法登记退款")
        await self._check_match_source(original_entry, ledger, match, settlement)
        refunded = self._money(
            await self.db.scalar(
                select(func.coalesce(func.sum(AerialReceiptRefund.amount), 0)).where(
                    AerialReceiptRefund.receipt_match_id == match.id,
                    AerialReceiptRefund.status == "active",
                )
            )
        )
        other_net = self._money(
            await self.db.scalar(
                select(func.coalesce(func.sum(AerialReceiptMatch.amount), 0)).where(
                    AerialReceiptMatch.settlement_id == settlement.id,
                    AerialReceiptMatch.status == "active",
                    AerialReceiptMatch.id != match.id,
                )
            )
        ) - self._money(
            await self.db.scalar(
                select(func.coalesce(func.sum(AerialReceiptRefund.amount), 0))
                .join(AerialReceiptMatch, AerialReceiptRefund.receipt_match_id == AerialReceiptMatch.id)
                .where(
                    AerialReceiptMatch.settlement_id == settlement.id,
                    AerialReceiptRefund.status == "active",
                    AerialReceiptMatch.id != match.id,
                )
            )
        )
        match_remaining = self._money(match.amount) - refunded
        settlement_available = self._money(settlement.amount) - other_net
        if other_net < ZERO or match_remaining > settlement_available:
            raise ValueError("匹配净额超过有效结算，请先核对")
        available = min(match_remaining, settlement_available)
        if amount > available:
            raise ValueError(f"该收款最多可退款 {available:.2f} 元")
        return {
            "account": account,
            "opening": opening,
            "entry": original_entry,
            "ledger": ledger,
            "match": match,
            "settlement": settlement,
            "amount": amount,
            "refunded": refunded,
            "available": available,
            "version": self._version({
                "account_id": str(account_id),
                "entry_date": entry_date.isoformat(),
                "refund_amount": str(amount),
                "match_id": str(match.id),
                "match_amount": str(self._money(match.amount)),
                "match_refunded": str(refunded),
                "settlement_id": str(settlement.id),
                "settlement_amount": str(self._money(settlement.amount)),
                "ledger_received": str(self._money(ledger.received_amount)),
                "opening_date": opening.entry_date.isoformat(),
            }),
        }

    async def preview_refund(self, match_id: UUID, account_id: UUID, entry_date, amount) -> dict:
        data = await self._refund_preview(match_id, account_id, entry_date, amount)
        return {
            "original_bank_entry_id": str(data["entry"].id),
            "receipt_match_id": str(data["match"].id),
            "ledger_id": str(data["ledger"].id),
            "ledger_no": data["ledger"].ledger_no,
            "settlement_id": str(data["settlement"].id),
            "original_amount": str(self._money(data["match"].amount)),
            "already_refunded": str(data["refunded"]),
            "maximum_refund": str(data["available"]),
            "refund_amount": str(data["amount"]),
            "account_name": data["account"].name,
            "entry_date": entry_date.isoformat(),
            "version": data["version"],
            "warning": "确认后会新增一笔银行支出退款，并在同一事务内减少对应作业实收与结算金额。",
        }

    async def register_refund(
        self,
        match_id: UUID,
        *,
        account_id: UUID,
        entry_date,
        amount,
        request_id: UUID,
        version: str,
        reason: str,
        counterparty_name: str | None = None,
        summary: str = "高空作业收款退款",
    ) -> dict:
        reason = (reason or "").strip()
        summary = (summary or "").strip()
        counterparty_name = (counterparty_name or "").strip() or None
        if not reason or len(reason) > 500:
            raise ValueError("请填写不超过500字的退款依据")
        if not summary or len(summary) > 255:
            raise ValueError("请填写不超过255字的退款摘要")
        previous = await self.db.scalar(
            select(AerialReceiptRefund).where(AerialReceiptRefund.request_id == request_id)
        )
        bank_service = BankLedgerService(self.db, self.current_user)
        if previous:
            refund_entry = await self.db.get(BankLedgerEntry, previous.refund_entry_id)
            if (
                previous.receipt_match_id != match_id
                or self._money(previous.amount) != self._money(amount)
                or refund_entry is None
                or refund_entry.account_id != account_id
                or refund_entry.entry_date != entry_date
                or self._money(refund_entry.amount) != self._money(amount)
                or refund_entry.counterparty_name != counterparty_name
                or refund_entry.summary != summary
            ):
                raise ValueError("请求编号已用于不同的收款退款")
            return {"refund": self._refund_dict(previous), "idempotent": True}

        data = await self._refund_preview(match_id, account_id, entry_date, amount, lock=True)
        if data["version"] != version:
            raise ValueError("原收款或账户数据已变化，请重新预览")
        refund_entry, created = await bank_service.create_entry(
            account_id,
            {
                "request_id": request_id,
                "entry_date": entry_date,
                "direction": "expense",
                "amount": data["amount"],
                "summary": summary,
                "counterparty_name": counterparty_name,
                "category": "收入退款",
            },
            self._actor_id(),
        )
        if (
            refund_entry.entry_type != "manual"
            or refund_entry.direction != "expense"
            or refund_entry.entry_date != entry_date
            or self._money(refund_entry.amount) != data["amount"]
            or refund_entry.counterparty_name != counterparty_name
            or refund_entry.summary != summary
        ):
            raise ValueError("请求编号已用于不同的银行支出")

        settlement = data["settlement"]
        ledger = data["ledger"]
        settlement_total_before = self._money(
            await self.db.scalar(
                select(func.coalesce(func.sum(AerialLedgerSettlement.amount), 0)).where(
                    AerialLedgerSettlement.ledger_id == ledger.id,
                    AerialLedgerSettlement.is_voided.is_(False),
                )
            )
        )
        legacy_baseline = self._money(ledger.received_amount) - settlement_total_before
        if legacy_baseline < ZERO:
            raise ValueError("作业实收小于有效结算合计，请先核对")
        settlement.amount = self._money(settlement.amount) - data["amount"]
        if settlement.amount == ZERO:
            settlement.is_voided = True
            settlement.reversed_at = datetime.now()
            settlement.reversed_by = self._actor_id()
            settlement.reversal_reason = f"收款全额退款：{reason}"
        refund = AerialReceiptRefund(
            request_id=request_id,
            refund_entry_id=refund_entry.id,
            receipt_match_id=data["match"].id,
            settlement_id=settlement.id,
            ledger_id=ledger.id,
            amount=data["amount"],
            source_snapshot={
                "refund_entry_id": str(refund_entry.id),
                "refund_entry_date": entry_date.isoformat(),
                "refund_entry_amount": str(data["amount"]),
                "original_entry_id": str(data["entry"].id),
                "original_match_id": str(data["match"].id),
                "original_match_amount": str(self._money(data["match"].amount)),
                "settlement_id": str(settlement.id),
                "ledger_id": str(ledger.id),
                "ledger_no": ledger.ledger_no,
                "counterparty_name": counterparty_name,
            },
            reason=reason,
            created_by=self._actor_id(),
        )
        self.db.add(refund)
        await self.db.flush()
        settlement_total_after = self._money(
            await self.db.scalar(
                select(func.coalesce(func.sum(AerialLedgerSettlement.amount), 0)).where(
                    AerialLedgerSettlement.ledger_id == ledger.id,
                    AerialLedgerSettlement.is_voided.is_(False),
                )
            )
        )
        self._recalculate_ledger(ledger, legacy_baseline + settlement_total_after)
        await self.db.flush()
        return {
            "refund": self._refund_dict(refund),
            "refund_entry_id": str(refund_entry.id),
            "bank_entry_created": created,
            "idempotent": False,
        }

    async def match(self, bank_entry_id: UUID, allocations: list[dict], *, request_id: UUID, version: str, reason: str):
        reason = (reason or "").strip()
        if not reason or len(reason) > 500:
            raise ValueError("请填写不超过500字的匹配依据")

        normalized_for_idempotency = sorted(
            (
                str(UUID(str(item["ledger_id"]))),
                str(self._money(item.get("amount"))),
                str(UUID(str(item["settlement_id"]))) if item.get("settlement_id") else None,
            )
            for item in allocations
        )
        prior = (
            await self.db.execute(
                select(AerialReceiptMatch)
                .where(AerialReceiptMatch.request_id == request_id)
                .order_by(AerialReceiptMatch.ledger_id)
            )
        ).scalars().all()
        if prior:
            prior_payload = sorted(
                (str(row.ledger_id), str(self._money(row.amount)), str(row.settlement_id) if row.mode == "linked_settlement" else None)
                for row in prior
            )
            if prior[0].bank_entry_id != bank_entry_id or normalized_for_idempotency != prior_payload:
                raise ValueError("请求编号已用于其他收款匹配")
            return {
                "request_id": str(request_id),
                "idempotent": True,
                "matches": [await self._match_dict(row) for row in prior],
            }

        data = await self._build_preview(bank_entry_id, allocations, lock=True)
        if data["version"] != version:
            raise ValueError("银行流水或作业数据已变化，请重新预览")

        from app.repositories.aerial_repo import AerialRepository

        repo = AerialRepository(self.db)
        created = []
        account = await self.db.get(CompanyAccount, data["entry"].account_id)
        account_method = {
            "bank": "bank_transfer", "wechat": "wechat", "alipay": "alipay", "cash": "cash", "other": "other",
        }.get(account.account_type if account else "other", "other")
        source_snapshot = {
            "bank_entry_id": str(data["entry"].id),
            "entry_date": data["entry"].entry_date.isoformat(),
            "entry_amount": str(self._money(data["entry"].amount)),
            "category": data["entry"].category,
            "summary": data["entry"].summary,
            "counterparty_name": data["entry"].counterparty_name,
            "order_id": str(data["entry"].order_id) if data["entry"].order_id else None,
            "payment_id": str(data["payment"].id) if data["payment"] else None,
            "payment_no": data["payment"].payment_no if data["payment"] else None,
        }
        for line in data["normalized"]:
            ledger = data["ledgers"][line["ledger_id"]]
            settlement = data["settlements"].get(line["settlement_id"]) if line["settlement_id"] else None
            mode = "linked_settlement" if settlement else "created_settlement"
            if settlement is None:
                settlement = await repo.create_settlement(
                    {
                        "ledger_id": ledger.id,
                        "amount": line["amount"],
                        "payment_method": data["payment"].payment_method if data["payment"] and data["payment"].payment_method else account_method,
                        "payment_time": data["payment"].paid_at if data["payment"] and data["payment"].paid_at else datetime.combine(data["entry"].entry_date, time.min),
                        "remark": f"关联已存在银行收入流水 {str(data['entry'].id)[:8]}",
                        "created_by": self._actor_id(),
                    }
                )
                next_received = self._money(ledger.received_amount) + line["amount"]
                self._recalculate_ledger(ledger, next_received)
            row = AerialReceiptMatch(
                request_id=request_id,
                bank_entry_id=data["entry"].id,
                ledger_id=ledger.id,
                settlement_id=settlement.id,
                amount=line["amount"],
                mode=mode,
                status="active",
                source_snapshot=source_snapshot,
                reason=reason,
                created_by=self._actor_id(),
            )
            self.db.add(row)
            created.append(row)
        await self.db.flush()
        return {
            "request_id": str(request_id),
            "idempotent": False,
            "matches": [await self._match_dict(row) for row in created],
        }

    @staticmethod
    def _recalculate_ledger(ledger: AerialDailyLedger, received: Decimal):
        values = AerialService(None)._calc_amounts(
            {
                "receivable_amount": ledger.receivable_amount,
                "discount_amount": ledger.discount_amount,
                "final_amount": ledger.final_amount,
                "received_amount": received,
                "settlement_type": ledger.settlement_type,
                "payment_status": ledger.payment_status,
                "personnel_wage_amount": ledger.personnel_wage_amount,
                "reimbursement_amount": ledger.reimbursement_amount,
                "vehicle_direct_cost": ledger.vehicle_direct_cost,
                "start_mileage": ledger.start_mileage,
                "end_mileage": ledger.end_mileage,
            }
        )
        for key in ("received_amount", "unpaid_amount", "payment_status", "gross_profit", "estimated_profit"):
            setattr(ledger, key, values[key])

    async def _match_dict(self, row: AerialReceiptMatch):
        refunds = (
            await self.db.execute(
                select(AerialReceiptRefund).where(
                    AerialReceiptRefund.receipt_match_id == row.id,
                    AerialReceiptRefund.status == "active",
                ).order_by(AerialReceiptRefund.created_at, AerialReceiptRefund.id)
            )
        ).scalars().all()
        refunded = sum(
            (AerialReceiptService._money(refund.amount) for refund in refunds), ZERO
        )
        return {
            "id": str(row.id),
            "request_id": str(row.request_id),
            "bank_entry_id": str(row.bank_entry_id),
            "ledger_id": str(row.ledger_id),
            "settlement_id": str(row.settlement_id),
            "amount": str(AerialReceiptService._money(row.amount)),
            "refunded_amount": str(refunded),
            "net_amount": str(AerialReceiptService._money(row.amount) - refunded),
            "mode": row.mode,
            "status": row.status,
            "reason": row.reason,
            "reversal_reason": row.reversal_reason,
            "reversed_at": row.reversed_at.isoformat() if row.reversed_at else None,
            "refunds": [AerialReceiptService._refund_dict(refund) for refund in refunds],
        }

    @staticmethod
    def _refund_dict(row: AerialReceiptRefund):
        return {
            "id": str(row.id),
            "request_id": str(row.request_id),
            "refund_entry_id": str(row.refund_entry_id),
            "receipt_match_id": str(row.receipt_match_id),
            "settlement_id": str(row.settlement_id),
            "ledger_id": str(row.ledger_id),
            "amount": str(AerialReceiptService._money(row.amount)),
            "status": row.status,
            "reason": row.reason,
            "created_at": row.created_at.isoformat() if row.created_at else None,
        }

    async def reverse(self, match_id: UUID, *, reason: str):
        reason = (reason or "").strip()
        if not reason or len(reason) > 500:
            raise ValueError("请填写不超过500字的撤销原因")
        initial = await self.db.scalar(select(AerialReceiptMatch).where(AerialReceiptMatch.id == match_id))
        if initial is None:
            raise ValueError("收款匹配不存在")
        entry = await self.db.scalar(
            select(BankLedgerEntry).where(BankLedgerEntry.id == initial.bank_entry_id).with_for_update()
        )
        ledger = await self.db.scalar(
            select(AerialDailyLedger).where(AerialDailyLedger.id == initial.ledger_id).with_for_update()
        )
        row = await self.db.scalar(
            select(AerialReceiptMatch).where(AerialReceiptMatch.id == match_id).with_for_update().execution_options(populate_existing=True)
        )
        if row.status == "reversed":
            if row.reversal_reason == reason:
                return {"match": await self._match_dict(row), "idempotent": True}
            raise ValueError("该匹配已撤销")
        if entry is None or ledger is None:
            raise ValueError("收款或作业来源已不存在，无法安全撤销")
        if await self.db.scalar(
            select(AerialReceiptRefund.id).where(
                AerialReceiptRefund.receipt_match_id == row.id,
                AerialReceiptRefund.status == "active",
            ).limit(1)
        ):
            raise ValueError("该收款已有退款记录，不能整笔撤销；请按实际资金记录核对后更正")

        settlement = await self.db.scalar(
            select(AerialLedgerSettlement)
            .where(AerialLedgerSettlement.id == row.settlement_id)
            .with_for_update()
        )
        if settlement is None:
            raise ValueError("结算明细已不存在，无法安全撤销")
        await self._check_match_source(entry, ledger, row, settlement)
        if self._money(row.amount) > self._money(settlement.amount):
            raise ValueError("匹配金额超过结算，请先核对")
        if row.mode == "created_settlement":
            if self._money(row.amount) != self._money(settlement.amount):
                raise ValueError("原匹配与结算金额不一致，不能整笔撤销")
            other_active = await self.db.scalar(
                select(AerialReceiptMatch.id).where(
                    AerialReceiptMatch.settlement_id == settlement.id,
                    AerialReceiptMatch.status == "active",
                    AerialReceiptMatch.id != row.id,
                ).limit(1)
            )
            if other_active:
                raise ValueError("该结算明细仍有其他有效匹配，请先撤销其他匹配")
            settlement_total_before = self._money(
                await self.db.scalar(
                    select(func.coalesce(func.sum(AerialLedgerSettlement.amount), 0)).where(
                        AerialLedgerSettlement.ledger_id == ledger.id,
                        AerialLedgerSettlement.is_voided.is_(False),
                    )
                )
            )
            legacy_baseline = self._money(ledger.received_amount) - settlement_total_before
            settlement.is_voided = True
            settlement.reversed_at = datetime.now()
            settlement.reversed_by = self._actor_id()
            settlement.reversal_reason = reason
            await self.db.flush()
            settlement_total_after = self._money(
                await self.db.scalar(
                    select(func.coalesce(func.sum(AerialLedgerSettlement.amount), 0)).where(
                        AerialLedgerSettlement.ledger_id == ledger.id,
                        AerialLedgerSettlement.is_voided.is_(False),
                    )
                )
            )
            self._recalculate_ledger(ledger, legacy_baseline + settlement_total_after)

        row.status = "reversed"
        row.reversed_at = datetime.now()
        row.reversed_by = self._actor_id()
        row.reversal_reason = reason
        await self.db.flush()
        return {"match": await self._match_dict(row), "idempotent": False}
