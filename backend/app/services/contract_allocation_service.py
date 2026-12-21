"""Contract-scoped, append-only adjustment of receipt allocation facts."""

from collections import defaultdict
from datetime import datetime
from decimal import Decimal, ROUND_HALF_UP
from hashlib import sha256
import json
from uuid import UUID

from sqlalchemy import exists, or_, select
from sqlalchemy.orm import selectinload

from app.models.business_document import BusinessDocument
from app.models.contract import Contract
from app.models.payment import Payment, PaymentAllocation
from app.repositories.payment_repo import PaymentRepository


CENT = Decimal("0.01")
ZERO = Decimal("0.00")


def _money(value) -> Decimal:
    return Decimal(str(value or 0)).quantize(CENT, rounding=ROUND_HALF_UP)


def _money_text(value) -> str:
    return f"{_money(value):.2f}"


class AllocationRevisionConflict(ValueError):
    """The source distribution changed after the user opened the editor."""


class ContractAllocationService:
    """Read and adjust all eligible receipt allocations within one contract."""

    def __init__(self, db):
        self.db = db
        self.repo = PaymentRepository(db)

    async def _load_state(self, contract_id: UUID, *, lock: bool = False) -> dict:
        contract_query = select(Contract).where(
            Contract.id == contract_id,
            Contract.deleted_at.is_(None),
        ).execution_options(populate_existing=True)
        if lock:
            contract_query = contract_query.with_for_update()
        contract = await self.db.scalar(contract_query)
        if contract is None:
            raise ValueError("合同不存在或已删除")

        order_ids = await self.repo.get_contract_order_ids(contract.id)
        orders: list[BusinessDocument] = []
        if order_ids:
            order_query = (
                select(BusinessDocument)
                .where(
                    BusinessDocument.id.in_(order_ids),
                    BusinessDocument.doc_type == "order",
                    BusinessDocument.deleted_at.is_(None),
                    BusinessDocument.status.not_in(("pending_confirm", "cancelled")),
                    BusinessDocument.customer_id == contract.customer_id,
                )
                .order_by(BusinessDocument.id)
                .execution_options(populate_existing=True)
            )
            if lock:
                order_query = order_query.with_for_update()
            loaded_orders = list((await self.db.scalars(order_query)).all())
        else:
            loaded_orders = []
        loaded_order_by_id = {order.id: order for order in loaded_orders}
        # Lock in UUID order to avoid deadlocks, but present/auto-allocate in
        # the contract's stable document-link order.
        orders = [loaded_order_by_id[order_id] for order_id in order_ids if order_id in loaded_order_by_id]
        order_by_id = {order.id: order for order in orders}

        allocation_in_contract = exists(
            select(PaymentAllocation.id).where(
                PaymentAllocation.payment_id == Payment.id,
                PaymentAllocation.contract_id == contract.id,
            ).correlate(Payment)
        )
        receipt_query = (
            select(Payment)
            .options(selectinload(Payment.allocations))
            .where(
                Payment.active(),
                or_(
                    allocation_in_contract,
                    Payment.document_id.in_(order_ids) if order_ids else False,
                ),
            )
            .order_by(Payment.paid_at, Payment.created_at, Payment.id)
            .execution_options(populate_existing=True)
        )
        if lock:
            receipt_query = receipt_query.with_for_update()
        receipts = list((await self.db.scalars(receipt_query)).all())

        legacy_contracts: dict[UUID, list[UUID]] = {}
        for payment in receipts:
            if not payment.allocations and payment.document_id:
                legacy_contracts[payment.id] = await self.repo.get_contract_ids_for_document(payment.document_id)

        referenced_order_ids = {
            allocation.document_id
            for payment in receipts
            for allocation in payment.allocations
            if allocation.document_id is not None
        }
        referenced_order_by_id = dict(order_by_id)
        missing_reference_ids = referenced_order_ids - set(referenced_order_by_id)
        if missing_reference_ids:
            referenced_query = select(BusinessDocument).where(BusinessDocument.id.in_(missing_reference_ids))
            referenced = list((await self.db.scalars(referenced_query)).all())
            referenced_order_by_id.update({row.id: row for row in referenced})

        receipt_rows = []
        editable_paid_by_order: dict[UUID, Decimal] = defaultdict(lambda: ZERO)
        for payment in receipts:
            allocations = list(payment.allocations or [])
            contract_ids = {row.contract_id for row in allocations}
            current: dict[UUID | None, Decimal] = defaultdict(lambda: ZERO)
            lock_reason = None
            inferred_legacy = False

            if allocations:
                if contract_ids != {contract.id}:
                    lock_reason = "收款分配涉及其他合同，暂不可调整"
                for row in allocations:
                    if row.contract_id == contract.id:
                        current[row.document_id] += _money(row.allocated_amount)
            else:
                linked_contracts = legacy_contracts.get(payment.id, [])
                if payment.document_id in order_by_id and linked_contracts == [contract.id]:
                    current[payment.document_id] += _money(payment.amount)
                    inferred_legacy = True
                else:
                    lock_reason = "历史收款合同归属不明确，暂不可调整"

            if payment.customer_id != contract.customer_id:
                lock_reason = "收款客户与合同不一致，暂不可调整"
            if payment.record_type != "receipt" or _money(payment.amount) <= ZERO:
                lock_reason = "退款或非到账记录只读，请通过原财务流水核对"
            if any(order_id is not None and order_id not in order_by_id for order_id in current):
                lock_reason = "包含已停用或不属于当前合同的订单，暂不可调整"

            assigned = sum(current.values(), ZERO)
            if any(amount < ZERO for amount in current.values()):
                lock_reason = "当前存在负向分配，需先核对历史记录"
            if assigned < ZERO:
                lock_reason = "当前分配合计小于零，需先核对历史记录"
            elif assigned > _money(payment.amount):
                lock_reason = "当前分配超过到账金额，需先核对历史记录"

            current_rows = []
            for order_id, amount in sorted(current.items(), key=lambda item: str(item[0] or "")):
                if amount == ZERO:
                    continue
                order = referenced_order_by_id.get(order_id) if order_id else None
                current_rows.append({
                    "order_id": str(order_id) if order_id else None,
                    "order_no": order.doc_no if order else ("合同预收" if order_id is None else "已停用订单"),
                    "project_name": order.project_name if order else None,
                    "amount": _money_text(amount),
                })

            editable = lock_reason is None
            if editable:
                for order_id, amount in current.items():
                    if order_id is not None:
                        editable_paid_by_order[order_id] += amount

            receipt_rows.append({
                "payment": payment,
                "payment_id": payment.id,
                "payment_no": payment.payment_no,
                "amount": _money(payment.amount),
                "paid_at": payment.paid_at.isoformat() if payment.paid_at else None,
                "bank_sourced": payment.bank_ledger_entry_id is not None,
                "remark": payment.remark,
                "editable": editable,
                "lock_reason": lock_reason,
                "inferred_legacy": inferred_legacy,
                "current": dict(current),
                "allocated_total": assigned,
                "unallocated_amount": _money(payment.amount) - assigned,
                "current_rows": current_rows,
            })

        order_rows = []
        for order in orders:
            paid = _money(await self.repo.get_document_paid_sum(order.id))
            total = _money(order.total_amount)
            fixed_paid = paid - editable_paid_by_order[order.id]
            order_rows.append({
                "document": order,
                "id": order.id,
                "order_no": order.doc_no,
                "project_name": order.project_name,
                "department": order.department,
                "status": order.status,
                "total_amount": total,
                "paid_amount": paid,
                "unpaid_amount": max(total - paid, ZERO),
                "fixed_paid_amount": fixed_paid,
            })

        contract_total = _money(await self._contract_total(contract))
        contract_paid = _money(await self.repo.get_contract_paid_sum(contract.id))
        revision_payload = {
            "contract_id": str(contract.id),
            "contract_total": _money_text(contract_total),
            "contract_paid": _money_text(contract_paid),
            "orders": [
                {
                    "id": str(row["id"]),
                    "total": _money_text(row["total_amount"]),
                    "paid": _money_text(row["paid_amount"]),
                }
                for row in order_rows
            ],
            "payments": [
                {
                    "id": str(row["payment_id"]),
                    "amount": _money_text(row["amount"]),
                    "paid_at": row["paid_at"],
                    "editable": row["editable"],
                    "lock_reason": row["lock_reason"],
                    "allocations": [
                        {"order_id": str(order_id) if order_id else None, "amount": _money_text(amount)}
                        for order_id, amount in sorted(row["current"].items(), key=lambda item: str(item[0] or ""))
                    ],
                }
                for row in receipt_rows
            ],
        }
        revision = sha256(json.dumps(
            revision_payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False
        ).encode("utf-8")).hexdigest()

        return {
            "contract": contract,
            "contract_total": contract_total,
            "contract_paid": contract_paid,
            "contract_unpaid": max(contract_total - contract_paid, ZERO),
            "orders": order_rows,
            "receipts": receipt_rows,
            "revision": revision,
        }

    async def _contract_total(self, contract: Contract) -> Decimal:
        from app.services.payment_service import PaymentService

        return await PaymentService(self.db)._get_contract_total(contract)

    @staticmethod
    def _serialize(state: dict) -> dict:
        contract = state["contract"]
        return {
            "revision": state["revision"],
            "contract": {
                "id": str(contract.id),
                "contract_no": contract.contract_no,
                "customer_name": contract.customer_name,
                "project_name": contract.project_name,
                "total_amount": _money_text(state["contract_total"]),
                "paid_amount": _money_text(state["contract_paid"]),
                "unpaid_amount": _money_text(state["contract_unpaid"]),
            },
            "orders": [
                {
                    "id": str(row["id"]),
                    "order_no": row["order_no"],
                    "project_name": row["project_name"],
                    "department": row["department"],
                    "status": row["status"],
                    "total_amount": _money_text(row["total_amount"]),
                    "paid_amount": _money_text(row["paid_amount"]),
                    "unpaid_amount": _money_text(row["unpaid_amount"]),
                    "fixed_paid_amount": _money_text(row["fixed_paid_amount"]),
                }
                for row in state["orders"]
            ],
            "payments": [
                {
                    "payment_id": str(row["payment_id"]),
                    "payment_no": row["payment_no"],
                    "amount": _money_text(row["amount"]),
                    "allocated_total": _money_text(row["allocated_total"]),
                    "unallocated_amount": _money_text(row["unallocated_amount"]),
                    "paid_at": row["paid_at"],
                    "bank_sourced": row["bank_sourced"],
                    "remark": row["remark"],
                    "editable": row["editable"],
                    "lock_reason": row["lock_reason"],
                    "inferred_legacy": row["inferred_legacy"],
                    "allocations": row["current_rows"],
                }
                for row in state["receipts"]
            ],
        }

    @staticmethod
    def _scope_receipt(state: dict, payment_id: UUID | None) -> dict:
        if not payment_id:
            return state
        target = next((row for row in state["receipts"] if row["payment_id"] == payment_id), None)
        if not target or not target["editable"]:
            raise ValueError("该收款不属于当前合同或已锁定，请刷新后核对")
        # Freeze all amounts outside this receipt, including other editable receipts.
        orders = [dict(row, fixed_paid_amount=row["paid_amount"] - target["current"].get(row["id"], ZERO))
                  for row in state["orders"]]
        revision = sha256(f'{state["revision"]}:{payment_id}'.encode()).hexdigest()
        return dict(state, orders=orders, receipts=[target], revision=revision)

    async def get_plan(self, contract_id: UUID, payment_id: UUID | None = None) -> dict:
        return self._serialize(self._scope_receipt(await self._load_state(contract_id), payment_id))

    async def adjust(self, contract_id: UUID, data: dict, user_id: UUID) -> dict:
        payment_id = data.get("payment_id")
        state = self._scope_receipt(await self._load_state(contract_id, lock=True), payment_id)
        if data["expected_revision"] != state["revision"]:
            raise AllocationRevisionConflict("合同收款分配已被其他操作更新，请刷新后重试")

        editable_rows = {row["payment_id"]: row for row in state["receipts"] if row["editable"]}
        order_rows = {row["id"]: row for row in state["orders"]}
        submitted_paid: dict[UUID, Decimal] = {}
        for target in data["orders"]:
            order_id = target["order_id"]
            if order_id in submitted_paid:
                raise ValueError("订单调整金额不能重复提交")
            if order_id not in order_rows:
                raise ValueError("调整目标必须是当前合同下的有效订单")
            submitted_paid[order_id] = _money(target["paid_amount"])

        if set(submitted_paid) != set(order_rows):
            raise ValueError("合同订单列表已变化，请刷新后重新提交")

        requested_contract_unallocated = _money(data["contract_unallocated_amount"])
        if requested_contract_unallocated < ZERO:
            raise ValueError("合同预收金额不能小于零")

        adjustable_total = sum(
            (_money(row["allocated_total"]) for row in editable_rows.values()),
            ZERO,
        )
        editable_paid_by_order: dict[UUID, Decimal] = {}
        paid_after_by_order: dict[UUID, Decimal] = {}
        for order_id, row in order_rows.items():
            paid_after = submitted_paid[order_id]
            fixed_paid = _money(row["fixed_paid_amount"])
            current_paid = _money(row["paid_amount"])
            total = _money(row["total_amount"])
            if paid_after < ZERO:
                raise ValueError(f"{row['order_no']} 调整后已收金额不能小于零")
            if paid_after < fixed_paid:
                raise ValueError(
                    f"{row['order_no']} 调整后已收金额不能低于不可调整的固定收款 {fixed_paid:.2f} 元"
                )
            if paid_after > total and paid_after > current_paid:
                raise ValueError(f"{row['order_no']} 调整后会新增超收，请重新分配")
            editable_paid_by_order[order_id] = _money(paid_after - fixed_paid)
            paid_after_by_order[order_id] = paid_after

        requested_adjustable_total = (
            sum(editable_paid_by_order.values(), ZERO) + requested_contract_unallocated
        )
        difference = _money(adjustable_total - requested_adjustable_total)
        if difference != ZERO:
            if difference > ZERO:
                raise ValueError(f"还有 {difference:.2f} 元未分配，请先完成金额平衡")
            raise ValueError(f"分配金额超出可调整金额 {-difference:.2f} 元，请重新核对")

        # Aggregate order targets are mapped to individual receipts by receipt
        # date, oldest first. Receipt totals remain unchanged, and all generated
        # allocation deltas remain append-only audit facts.
        proposed_by_payment: dict[UUID, dict[UUID | None, Decimal]] = {
            payment_id: dict.fromkeys([None, *order_rows.keys()], ZERO)
            for payment_id in editable_rows
        }
        remaining_by_payment = {
            payment_id: _money(row["allocated_total"])
            for payment_id, row in editable_rows.items()
        }
        allocation_targets = [
            (order_id, amount)
            for order_id, amount in editable_paid_by_order.items()
            if amount > ZERO
        ]
        allocation_targets.append((None, requested_contract_unallocated))
        for target_id, target_amount in allocation_targets:
            remaining_target = _money(target_amount)
            for payment_id in editable_rows:
                if remaining_target <= ZERO:
                    break
                available = remaining_by_payment[payment_id]
                if available <= ZERO:
                    continue
                assigned = min(available, remaining_target)
                proposed_by_payment[payment_id][target_id] += assigned
                remaining_by_payment[payment_id] -= assigned
                remaining_target -= assigned
            if remaining_target != ZERO:
                raise ValueError("收款可调整金额不足以满足订单分配目标，请刷新后重试")

        changes = []
        for payment_id, row in editable_rows.items():
            proposed = proposed_by_payment[payment_id]
            if sum(proposed.values(), ZERO) != row["allocated_total"]:
                raise ValueError("收款分配金额未平衡，请刷新后重试")
            current = row["current"]
            all_targets = set(current) | set(proposed)
            if any(_money(current.get(target, ZERO)) != _money(proposed.get(target, ZERO)) for target in all_targets):
                changes.append({
                    "payment_id": str(payment_id),
                    "payment_no": row["payment_no"],
                    "payment_amount": _money_text(row["amount"]),
                    "before": [
                        {"order_id": str(target) if target else None, "amount": _money_text(amount)}
                        for target, amount in sorted(current.items(), key=lambda item: str(item[0] or ""))
                    ],
                    "after": [
                        {"order_id": str(target) if target else None, "amount": _money_text(amount)}
                        for target, amount in sorted(proposed.items(), key=lambda item: str(item[0] or ""))
                        if amount != ZERO
                    ],
                })

        if not changes:
            raise ValueError("分配内容没有变化")

        from app.services.payment_service import StatementService

        contract = state["contract"]
        await StatementService(self.db).capture_confirmed_for_customer(contract.customer_id)
        for payment_id, row in editable_rows.items():
            payment: Payment = row["payment"]
            proposed = proposed_by_payment[payment_id]
            current = row["current"]
            if row["inferred_legacy"]:
                for target, amount in current.items():
                    if amount == ZERO:
                        continue
                    payment.allocations.append(PaymentAllocation(
                        payment_id=payment.id,
                        contract_id=contract.id,
                        document_id=target,
                        allocated_amount=amount,
                        allocation_type="order" if target else "contract",
                        created_by=user_id,
                    ))
            for target in set(current) | set(proposed):
                delta = _money(proposed.get(target, ZERO) - current.get(target, ZERO))
                if delta == ZERO:
                    continue
                payment.allocations.append(PaymentAllocation(
                    payment_id=payment.id,
                    contract_id=contract.id,
                    document_id=target,
                    allocated_amount=delta,
                    allocation_type="order" if target else "contract",
                    created_by=user_id,
                ))

        for order_id, paid in paid_after_by_order.items():
            row = order_rows[order_id]
            order: BusinessDocument = row["document"]
            if paid == row["paid_amount"]:
                continue
            order.paid_amount = paid
            order.unpaid_amount = max(_money(row["total_amount"]) - paid, ZERO)
            order.updated_at = datetime.now()

        contract.paid_amount = _money(await self.repo.get_contract_paid_sum(contract.id))
        contract_total = _money(await self._contract_total(contract))
        contract.unpaid_amount = max(contract_total - contract.paid_amount, ZERO)
        await self.db.flush()
        await StatementService(self.db).refresh_drafts_for_customer(contract.customer_id)

        updated = self._scope_receipt(await self._load_state(contract_id), payment_id)
        before = {
            "revision": state["revision"],
            "orders": [
                {
                    "order_id": str(row["id"]),
                    "order_no": row["order_no"],
                    "paid_amount": _money_text(row["paid_amount"]),
                    "unpaid_amount": _money_text(row["unpaid_amount"]),
                }
                for row in state["orders"]
            ],
            "contract_unallocated_amount": _money_text(sum(
                (receipt["current"].get(None, ZERO) for receipt in editable_rows.values()),
                ZERO,
            )),
            "payments": [
                {
                    "payment_id": change["payment_id"],
                    "payment_no": change["payment_no"],
                    "payment_amount": change["payment_amount"],
                    "allocations": change["before"],
                }
                for change in changes
            ],
        }
        after = {
            "revision": updated["revision"],
            "orders": [
                {
                    "order_id": str(row["id"]),
                    "order_no": row["order_no"],
                    "paid_amount": _money_text(row["paid_amount"]),
                    "unpaid_amount": _money_text(row["unpaid_amount"]),
                }
                for row in updated["orders"]
            ],
            "contract_unallocated_amount": _money_text(requested_contract_unallocated),
            "payments": [
                {
                    "payment_id": change["payment_id"],
                    "payment_no": change["payment_no"],
                    "payment_amount": change["payment_amount"],
                    "allocations": change["after"],
                }
                for change in changes
            ],
            "reason": data["reason"].strip(),
        }
        return {"plan": self._serialize(updated), "before": before, "after": after}
