import json
from collections import defaultdict
from datetime import date
from decimal import Decimal
from hashlib import sha256
from uuid import UUID

from sqlalchemy import and_, case, exists, func, or_, select
from sqlalchemy.orm import aliased

from app.models.aerial import AerialReceiptMatch
from app.models.bank_ledger import MAIN_BUSINESS_INCOME, BankLedgerEntry
from app.models.business_document import BusinessDocument
from app.models.company_account import CompanyAccount
from app.models.contract import Contract
from app.models.payment import Payment, PaymentAllocation
from app.repositories.payment_repo import (
    PaymentRepository,
    effective_order_payment_match,
)
from app.services.bank_ledger_service import BankLedgerService
from app.services.payment_service import PaymentService


class BankReceiptRevisionConflict(ValueError):
    """A receipt or its allocation changed after confirmation was requested."""


class BankReceiptService:
    def __init__(self, db):
        self.db = db

    @staticmethod
    def _requires_review(entry_id):
        original = aliased(Payment)
        refund = aliased(Payment)
        has_refund = exists(select(refund.id).where(
            refund.reference_payment_id == original.id,
            refund.record_type == "refund",
            refund.is_voided.is_(False),
        ).correlate(original))
        has_credit_transfer = exists(select(PaymentAllocation.id).where(
            PaymentAllocation.payment_id == original.id,
            PaymentAllocation.allocated_amount < 0,
        ).correlate(original))
        return exists(select(original.id).where(
            original.bank_ledger_entry_id == entry_id,
            original.archive_batch_id.is_not(None),
            original.is_voided.is_(False),
            or_(has_refund, has_credit_transfer),
        ).correlate(BankLedgerEntry))

    @staticmethod
    def _aerial_used(entry_id):
        return exists(select(AerialReceiptMatch.id).where(
            AerialReceiptMatch.bank_entry_id == entry_id,
            AerialReceiptMatch.status == "active",
        ).correlate(BankLedgerEntry))

    async def list_entries(
        self, page: int, page_size: int, *, account_id=None, status=None,
        start_date=None, end_date=None, keyword=None, contract_id=None,
        order_id=None, customer_id=None, entry_id=None,
    ):
        if start_date and end_date and start_date > end_date:
            raise ValueError("开始日期不能晚于结束日期")

        allocation_contract = (
            select(PaymentAllocation.contract_id)
            .where(PaymentAllocation.payment_id == Payment.id)
            .order_by(PaymentAllocation.created_at, PaymentAllocation.id)
            .limit(1)
            .correlate(Payment)
            .scalar_subquery()
        )
        requires_review = or_(self._requires_review(BankLedgerEntry.id), self._aerial_used(BankLedgerEntry.id))
        status_column = case(
            (Payment.id.is_not(None), "linked"), (requires_review, "review"), else_="unlinked"
        )
        contract_pending = (
            select(func.coalesce(func.sum(PaymentAllocation.allocated_amount), 0))
            .where(PaymentAllocation.payment_id == Payment.id, PaymentAllocation.document_id.is_(None))
            .correlate(Payment).scalar_subquery()
        )
        order_hint = case(
            (Payment.id.is_(None), BankLedgerEntry.order_id),
            (effective_order_payment_match(Payment.document_id), Payment.document_id),
            else_=None,
        )
        query = (
            select(
                BankLedgerEntry.id, BankLedgerEntry.account_id, BankLedgerEntry.entry_date,
                BankLedgerEntry.counterparty_name, BankLedgerEntry.summary, BankLedgerEntry.amount,
                BankLedgerEntry.created_at, order_hint.label("order_id"),
                BusinessDocument.doc_no.label("order_no"),
                CompanyAccount.name.label("account_name"),
                case(
                    (CompanyAccount.account_type == "bank", func.right(CompanyAccount.account_number, 4)),
                    else_=None,
                ).label("account_last_four"),
                Payment.id.label("payment_id"), Payment.payment_no,
                Contract.id.label("contract_id"), Contract.contract_no, Contract.customer_name,
                contract_pending.label("contract_pending_amount"),
                status_column.label("status"),
            )
            .select_from(BankLedgerEntry)
            .join(CompanyAccount, CompanyAccount.id == BankLedgerEntry.account_id)
            .outerjoin(Payment, and_(
                Payment.bank_ledger_entry_id == BankLedgerEntry.id,
                Payment.record_type == "receipt", Payment.active(),
            ))
            .outerjoin(Contract, Contract.id == allocation_contract)
            .outerjoin(BusinessDocument, BusinessDocument.id == order_hint)
            .where(BankLedgerEntry.main_business_income())
        )
        if account_id:
            query = query.where(BankLedgerEntry.account_id == account_id)
        if status:
            query = query.where(status_column == status)
        if start_date:
            query = query.where(BankLedgerEntry.entry_date >= start_date)
        if end_date:
            query = query.where(BankLedgerEntry.entry_date <= end_date)
        if keyword and keyword.strip():
            pattern = f"%{keyword.strip()}%"
            query = query.where(or_(
                BankLedgerEntry.counterparty_name.ilike(pattern), BankLedgerEntry.summary.ilike(pattern),
                Contract.contract_no.ilike(pattern), Contract.customer_name.ilike(pattern),
                BusinessDocument.doc_no.ilike(pattern), Payment.payment_no.ilike(pattern),
            ))
        if contract_id:
            query = query.where(Contract.id == contract_id)
        if customer_id:
            query = query.where(Payment.customer_id == customer_id)
        if order_id:
            query = query.where(or_(
                and_(Payment.id.is_(None), BankLedgerEntry.order_id == order_id),
                effective_order_payment_match(order_id),
            ))
        if entry_id:
            query = query.where(BankLedgerEntry.id == entry_id)

        total = await self.db.scalar(select(func.count()).select_from(query.subquery()))
        rows = (await self.db.execute(
            query.order_by(
                BankLedgerEntry.entry_date.desc(), BankLedgerEntry.created_at.desc(), BankLedgerEntry.id.desc(),
            ).offset((page - 1) * page_size).limit(page_size)
        )).mappings().all()
        return [dict(row) for row in rows], total or 0

    async def _lock_entry(self, entry_id: UUID):
        entry = await self.db.scalar(
            select(BankLedgerEntry).where(
                BankLedgerEntry.id == entry_id, BankLedgerEntry.main_business_income(),
            ).with_for_update()
        )
        if entry is None:
            raise ValueError("流水不存在，或其分类已变更，请刷新收款记录")
        return entry

    async def link(
        self, entry_id: UUID, contract_id: UUID, order_id: UUID | None, *,
        expected_amount: Decimal, expected_date: date, created_by: UUID,
    ):
        entry = await self._lock_entry(entry_id)
        if entry.amount != expected_amount or entry.entry_date != expected_date:
            raise ValueError("流水的金额或日期已变更，请刷新后重新关联")
        if await self._active_payment_id(entry.id):
            raise ValueError("该流水已经关联，请刷新收款记录")
        if await self.db.scalar(select(self._aerial_used(entry.id))):
            raise ValueError("该流水已分配给高空作业，不能再整笔关联合同")
        if await self.db.scalar(select(self._requires_review(entry.id))):
            raise ValueError("该流水的历史收款涉及退款或预收转分配，请先核对再处理")
        contract = await self.db.get(Contract, contract_id)
        if contract is None or contract.deleted_at is not None or not contract.customer_id:
            raise ValueError("请选择已关联客户的有效合同")
        account = await self.db.get(CompanyAccount, entry.account_id)

        return await PaymentService(self.db).create_payment(
            {
                "contract_id": contract_id,
                "order_id": order_id,
                "customer_id": contract.customer_id,
                "amount": entry.amount,
                "paid_at": entry.entry_date.isoformat(),
                "payment_account_id": entry.account_id,
                "payment_method": BankLedgerService._payment_method(account),
                "remark": entry.summary,
            },
            created_by,
            bank_ledger_entry_id=entry.id,
        )

    async def _active_payment_id(self, entry_id):
        return await self.db.scalar(select(Payment.id).where(
            Payment.bank_ledger_entry_id == entry_id, Payment.active(),
        ))

    @staticmethod
    def _net_allocations(payment):
        net = defaultdict(lambda: Decimal("0.00"))
        for row in payment.allocations:
            net[row.contract_id, row.document_id] += row.allocated_amount
        return net

    @staticmethod
    def _revision(entry, payment, has_refunds):
        payload = {
            "entry": [str(entry.id), entry.category, entry.entry_date.isoformat(), str(entry.amount)],
            "payment": [
                str(payment.id), str(payment.amount), str(payment.document_id), str(payment.updated_at),
                str(payment.archive_batch_id), payment.is_voided, has_refunds,
            ],
            "allocations": sorted([
                str(row.id), str(row.contract_id), str(row.document_id), str(row.allocated_amount),
            ] for row in payment.allocations),
        }
        return sha256(json.dumps(payload, sort_keys=True).encode()).hexdigest()

    @staticmethod
    def _whole_unlink_block(payment, has_refunds):
        if payment.archive_batch_id is not None:
            return "历史归档收款仅供核对"
        if has_refunds:
            return "该收款已有实际退款，请先核对退款流水"
        if any(row.allocated_amount < 0 for row in payment.allocations):
            return "该收款已发生预收转出或重新分配，请在应收管理中核对资金分配"
        return None

    async def _unlink_preview(self, entry, payment):
        has_refunds = await PaymentService(self.db).has_active_refunds(payment.id)
        blocked_reason = self._whole_unlink_block(payment, has_refunds)
        allocations = {
            (row.contract_id, row.document_id): (row.contract.contract_no, row.document.doc_no if row.document else None)
            for row in payment.allocations
        }
        rows = [
            {"contract_no": allocations[key][0], "order_no": allocations[key][1], "amount": str(amount)}
            for key, amount in self._net_allocations(payment).items() if amount
        ]
        if not rows and payment.document:
            rows.append({"contract_no": None, "order_no": payment.document.doc_no, "amount": str(payment.amount)})
        return {
            "payment_id": str(payment.id), "payment_no": payment.payment_no,
            "entry_date": entry.entry_date.isoformat(), "amount": str(entry.amount),
            "allocations": rows, "blocked_reason": blocked_reason,
            "revision": self._revision(entry, payment, has_refunds),
        }

    async def preview_unlink(self, entry_id: UUID):
        entry = await self.db.scalar(select(BankLedgerEntry).where(
            BankLedgerEntry.id == entry_id, BankLedgerEntry.main_business_income(),
        ))
        payment_id = await self._active_payment_id(entry_id) if entry else None
        payment = await PaymentRepository(self.db).get_by_id(payment_id) if payment_id else None
        if not payment or not self._is_active_receipt(payment):
            raise ValueError("该流水当前没有可取消的收款关联，请刷新列表")
        return await self._unlink_preview(entry, payment)

    @staticmethod
    def _is_active_receipt(payment):
        return payment.record_type == "receipt" and not payment.is_voided and payment.archive_batch_id is None

    async def unlink(self, entry_id: UUID, payment_id: UUID, reason: str, *, expected_revision: str):
        entry = await self._lock_entry(entry_id)
        if await self._active_payment_id(entry.id) != payment_id:
            raise BankReceiptRevisionConflict("流水关联已变更，请重新查看影响")
        payments = PaymentService(self.db)
        payment = await payments.lock_payment_for_void(payment_id)
        if not self._is_active_receipt(payment) or payment.bank_ledger_entry_id != entry.id:
            raise BankReceiptRevisionConflict("流水关联已变更，请重新查看影响")
        preview = await self._unlink_preview(entry, payment)
        if expected_revision != preview["revision"]:
            raise BankReceiptRevisionConflict("收款分配已变更，请重新查看影响")
        if preview["blocked_reason"]:
            raise ValueError(preview["blocked_reason"])
        return await payments.void_locked_payment(payment, reason, bank_ledger_entry_id=entry.id)

    @staticmethod
    def _related_receipt_conditions(order_id):
        successor = aliased(Payment)
        has_active_successor = exists(select(successor.id).where(
            successor.bank_ledger_entry_id == Payment.bank_ledger_entry_id, successor.active(),
        ).correlate(Payment))
        return (
            Payment.bank_ledger_entry_id.is_not(None), Payment.record_type == "receipt",
            Payment.is_voided.is_(False), effective_order_payment_match(order_id),
            or_(Payment.archive_batch_id.is_(None), ~has_active_successor),
        )

    async def _related_receipts(self, order_id):
        query = select(Payment).where(*self._related_receipt_conditions(order_id)).order_by(Payment.id)
        query = query.execution_options(populate_existing=True)
        return (await self.db.scalars(query)).all()

    async def order_edit_scope(self, order_id):
        affected = select(Payment.id, Payment.bank_ledger_entry_id, Payment.document_id).where(
            *self._related_receipt_conditions(order_id),
        ).subquery()
        rows = (await self.db.execute(select(
            affected.c.id, affected.c.bank_ledger_entry_id, affected.c.document_id,
            PaymentAllocation.contract_id, PaymentAllocation.document_id.label("allocation_order_id"),
        ).outerjoin(PaymentAllocation, PaymentAllocation.payment_id == affected.c.id))).all()
        linked_contract_ids = await PaymentRepository(self.db).get_contract_ids_for_document(order_id)
        return {
            "entries": {row.bank_ledger_entry_id for row in rows},
            "contracts": set(linked_contract_ids) | {row.contract_id for row in rows if row.contract_id},
            "orders": {order_id} | {oid for row in rows for oid in (row.document_id, row.allocation_order_id) if oid},
            "receipts": {row.id for row in rows},
        }

    async def lock_order_edit_scope(self, scope):
        # The bank association path locks cash entry → contract → order → payment.
        for model, key in ((BankLedgerEntry, "entries"), (Contract, "contracts"), (BusinessDocument, "orders")):
            if scope[key]:
                await self.db.execute(select(model.id).where(model.id.in_(scope[key]))
                                      .order_by(model.id).with_for_update())

    async def plan_order_amount_change(self, order_id, *, can_unlink, can_allocate):
        payments = PaymentService(self.db)
        repo = PaymentRepository(self.db)
        result = []
        for receipt in await self._related_receipts(order_id):
            entry = await self.db.get(BankLedgerEntry, receipt.bank_ledger_entry_id, populate_existing=True)
            net = self._net_allocations(receipt)
            contract_ids = {contract_id for contract_id, _ in net}
            target_amount = sum((amount for (_, doc_id), amount in net.items() if doc_id == order_id), Decimal("0.00"))
            if not net:
                target_amount = receipt.amount
            contract_id = next(iter(contract_ids)) if len(contract_ids) == 1 else None
            contract = await self.db.get(Contract, contract_id, populate_existing=True) if contract_id else None
            has_refunds = await payments.has_active_refunds(receipt.id)
            unlink_block = self._whole_unlink_block(receipt, has_refunds)
            exclusive = target_amount == receipt.amount and all(
                doc_id == order_id or amount == 0 for (_, doc_id), amount in net.items()
            )

            action = "review"
            if receipt.archive_batch_id is not None or has_refunds:
                reason = unlink_block
            elif (not entry or entry.entry_type != "manual" or entry.direction != "income"
                  or entry.category != MAIN_BUSINESS_INCOME or entry.amount != receipt.amount):
                reason = "流水类别或金额与原收款不一致"
            elif (not contract or contract.deleted_at is not None or contract.status in {"cancelled", "terminated"}
                  or receipt.customer_id != contract.customer_id or target_amount <= 0
                  or any(amount < 0 for amount in net.values()) or sum(net.values()) != receipt.amount
                  or contract_id not in await repo.get_contract_ids_for_document(order_id)):
                reason = "收款的合同或有效分配需由财务核对"
            elif exclusive and unlink_block:
                reason = unlink_block
            elif not (can_unlink if exclusive else can_allocate):
                reason = "当前账号无对应的收款处理权限"
            else:
                action, reason = ("unlink", None) if exclusive else ("return_to_contract", None)

            result.append({
                "action": action, "reason": reason, "payment_id": str(receipt.id),
                "payment_no": receipt.payment_no, "contract_id": str(contract_id) if contract_id else None,
                "contract_no": contract.contract_no if contract else None, "order_amount": str(target_amount),
                "payment_amount": str(receipt.amount),
                "entry_id": str(receipt.bank_ledger_entry_id),
                "revision": self._revision(entry, receipt, has_refunds) if entry else None,
            })
        return result

    async def apply_order_amount_change(self, order, plan, reason, operated_by):
        payments = PaymentService(self.db)
        for row in plan:
            action = row["action"]
            if action == "review":
                continue
            payment_id = UUID(row["payment_id"])
            if action == "unlink":
                payment = await payments.repo.get_by_id(payment_id, for_update=True)
                await payments.void_locked_payment(
                    payment, reason, bank_ledger_entry_id=UUID(row["entry_id"]),
                )
                continue

            amount = Decimal(row["order_amount"])
            for document_id, delta in ((order.id, -amount), (None, amount)):
                self.db.add(PaymentAllocation(
                    payment_id=payment_id, contract_id=UUID(row["contract_id"]),
                    document_id=document_id, allocated_amount=delta,
                    allocation_type="order" if document_id else "contract", created_by=operated_by,
                ))
        await self.db.flush()
