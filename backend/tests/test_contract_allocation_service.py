"""Focused regression tests for aggregate contract receipt allocation changes."""

from datetime import datetime, timezone
from decimal import Decimal
from types import SimpleNamespace
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest

import app.services.contract_allocation_service as allocation_module
from app.services.contract_allocation_service import (
    AllocationRevisionConflict,
    ContractAllocationService,
)


def make_state():
    contract_id = uuid4()
    customer_id = uuid4()
    order_a_id, order_b_id = uuid4(), uuid4()
    payment_a_id, payment_b_id = uuid4(), uuid4()
    contract = SimpleNamespace(
        id=contract_id,
        customer_id=customer_id,
        contract_no="C-TEST-1",
        customer_name="测试客户",
        project_name="测试合同",
        paid_amount=Decimal("110.00"),
        unpaid_amount=Decimal("90.00"),
    )

    orders = []
    for order_id, order_no, project, paid in (
        (order_a_id, "O-TEST-1", "项目甲", Decimal("60.00")),
        (order_b_id, "O-TEST-2", "项目乙", Decimal("50.00")),
    ):
        document = SimpleNamespace(
            id=order_id,
            doc_no=order_no,
            project_name=project,
            department="测试部门",
            status="confirmed",
            total_amount=Decimal("100.00"),
            paid_amount=paid,
            unpaid_amount=Decimal("100.00") - paid,
            updated_at=None,
        )
        orders.append({
            "document": document,
            "id": order_id,
            "order_no": order_no,
            "project_name": project,
            "department": "测试部门",
            "status": "confirmed",
            "total_amount": Decimal("100.00"),
            "paid_amount": paid,
            "unpaid_amount": Decimal("100.00") - paid,
            "fixed_paid_amount": Decimal("0.00"),
        })

    paid_a = datetime(2026, 11, 1, tzinfo=timezone.utc)
    paid_b = datetime(2026, 11, 2, tzinfo=timezone.utc)
    payments = []
    for payment_id, payment_no, amount, paid_at, allocation_map in (
        (payment_a_id, "PAY-TEST-1", Decimal("60.00"), paid_a, {order_a_id: Decimal("60.00")}),
        (payment_b_id, "PAY-TEST-2", Decimal("70.00"), paid_b, {order_b_id: Decimal("50.00")}),
    ):
        payment = SimpleNamespace(
            id=payment_id,
            payment_no=payment_no,
            amount=amount,
            paid_at=paid_at,
            bank_ledger_entry_id=uuid4(),
            remark="原收款备注",
            allocations=[
                SimpleNamespace(
                    contract_id=contract_id,
                    document_id=order_id,
                    allocated_amount=allocation_amount,
                    allocation_type="order",
                    created_by=None,
                )
                for order_id, allocation_amount in allocation_map.items()
            ],
        )
        current_rows = [
            {
                "order_id": str(order_id),
                "order_no": next(row["order_no"] for row in orders if row["id"] == order_id),
                "project_name": next(row["project_name"] for row in orders if row["id"] == order_id),
                "amount": f"{amount_for_order:.2f}",
            }
            for order_id, amount_for_order in allocation_map.items()
        ]
        assigned = sum(allocation_map.values(), Decimal("0.00"))
        payments.append({
            "payment": payment,
            "payment_id": payment_id,
            "payment_no": payment_no,
            "amount": amount,
            "paid_at": paid_at.isoformat(),
            "bank_sourced": True,
            "remark": payment.remark,
            "editable": True,
            "lock_reason": None,
            "inferred_legacy": False,
            "current": allocation_map,
            "allocated_total": assigned,
            "unallocated_amount": amount - assigned,
            "current_rows": current_rows,
        })

    state = {
        "contract": contract,
        "contract_total": Decimal("200.00"),
        "contract_paid": Decimal("110.00"),
        "contract_unpaid": Decimal("90.00"),
        "orders": orders,
        "receipts": payments,
        "revision": "a" * 64,
    }
    return state, order_a_id, order_b_id


def make_updated_state(state, order_a_id, order_b_id, *, order_targets=None, payment_targets=None):
    order_targets = order_targets or {order_a_id: Decimal("55.00"), order_b_id: Decimal("55.00")}
    payment_targets = payment_targets or [
        {order_a_id: Decimal("55.00"), order_b_id: Decimal("5.00")},
        {order_b_id: Decimal("50.00")},
    ]
    updated = {**state, "revision": "b" * 64}
    updated["orders"] = [
        {
            **row,
            "paid_amount": order_targets[row["id"]],
            "unpaid_amount": row["total_amount"] - order_targets[row["id"]],
        }
        for row in state["orders"]
    ]
    updated["receipts"] = []
    for receipt, targets in zip(state["receipts"], payment_targets):
        current_rows = [
            {
                "order_id": str(order_id),
                "order_no": next(row["order_no"] for row in state["orders"] if row["id"] == order_id),
                "project_name": next(row["project_name"] for row in state["orders"] if row["id"] == order_id),
                "amount": f"{amount:.2f}",
            }
            for order_id, amount in targets.items()
            if amount
        ]
        updated["receipts"].append({
            **receipt,
            "current": targets,
            "allocated_total": sum(targets.values(), Decimal("0.00")),
            "current_rows": current_rows,
        })
    return updated


def make_service(monkeypatch, states):
    db = SimpleNamespace(flush=AsyncMock())
    service = ContractAllocationService(db)
    service.repo = SimpleNamespace(get_contract_paid_sum=AsyncMock(return_value=Decimal("110.00")))
    service._contract_total = AsyncMock(return_value=Decimal("200.00"))
    service._load_state = AsyncMock(side_effect=states)
    monkeypatch.setattr(
        allocation_module,
        "PaymentAllocation",
        lambda **values: SimpleNamespace(**values),
    )
    statement_service = SimpleNamespace(
        capture_confirmed_for_customer=AsyncMock(),
        refresh_drafts_for_customer=AsyncMock(),
    )
    monkeypatch.setattr(
        "app.services.payment_service.StatementService",
        lambda _db: statement_service,
    )
    return service, db, statement_service


@pytest.mark.asyncio
async def test_adjust_reallocates_oldest_receipts_and_preserves_payment_and_ledger(monkeypatch):
    state, order_a_id, order_b_id = make_state()
    updated_state = make_updated_state(state, order_a_id, order_b_id)
    service, db, statement_service = make_service(monkeypatch, [state, updated_state])
    payment_snapshots = [
        (row["payment"].amount, row["payment"].paid_at, row["payment"].bank_ledger_entry_id)
        for row in state["receipts"]
    ]
    original_allocation_counts = [len(row["payment"].allocations) for row in state["receipts"]]

    result = await service.adjust(
        state["contract"].id,
        {
            "expected_revision": state["revision"],
            "reason": "按客户确认的订单归属调整",
            "orders": [
                {"order_id": order_a_id, "paid_amount": Decimal("55.00")},
                {"order_id": order_b_id, "paid_amount": Decimal("55.00")},
            ],
            "contract_unallocated_amount": Decimal("0.00"),
        },
        uuid4(),
    )

    assert [row["paid_amount"] for row in result["plan"]["orders"]] == ["55.00", "55.00"]
    assert [row["unpaid_amount"] for row in result["plan"]["orders"]] == ["45.00", "45.00"]
    assert result["after"]["reason"] == "按客户确认的订单归属调整"
    assert db.flush.await_count == 1
    statement_service.capture_confirmed_for_customer.assert_awaited_once_with(state["contract"].customer_id)
    statement_service.refresh_drafts_for_customer.assert_awaited_once_with(state["contract"].customer_id)

    expected_allocations = [
        {order_a_id: Decimal("55.00"), order_b_id: Decimal("5.00")},
        {order_b_id: Decimal("50.00")},
    ]
    appended_delta_counts = []
    for index, row in enumerate(state["receipts"]):
        payment = row["payment"]
        deltas = payment.allocations[original_allocation_counts[index]:]
        appended_delta_counts.append(len(deltas))
        resulting = dict(row["current"])
        for delta in deltas:
            resulting[delta.document_id] = resulting.get(delta.document_id, Decimal("0.00")) + delta.allocated_amount
        assert {key: value for key, value in resulting.items() if value} == expected_allocations[index]
        assert len(payment.allocations) >= original_allocation_counts[index]
        assert (payment.amount, payment.paid_at, payment.bank_ledger_entry_id) == payment_snapshots[index]
    assert appended_delta_counts == [2, 0]  # Only changed receipts receive append-only deltas.


@pytest.mark.asyncio
async def test_adjust_rejects_unbalanced_totals_before_writing(monkeypatch):
    state, order_a_id, order_b_id = make_state()
    service, db, _ = make_service(monkeypatch, [state])

    with pytest.raises(ValueError, match="还有 10.00 元未分配"):
        await service.adjust(
            state["contract"].id,
            {
                "expected_revision": state["revision"],
                "reason": "测试不平衡金额",
                "orders": [
                    {"order_id": order_a_id, "paid_amount": Decimal("55.00")},
                    {"order_id": order_b_id, "paid_amount": Decimal("45.00")},
                ],
                "contract_unallocated_amount": Decimal("0.00"),
            },
            uuid4(),
        )

    assert db.flush.await_count == 0
    assert [len(row["payment"].allocations) for row in state["receipts"]] == [1, 1]


@pytest.mark.asyncio
async def test_adjust_rejects_paid_amount_below_fixed_receipts(monkeypatch):
    state, order_a_id, order_b_id = make_state()
    state["orders"][0]["paid_amount"] = Decimal("70.00")
    state["orders"][0]["fixed_paid_amount"] = Decimal("10.00")
    service, db, _ = make_service(monkeypatch, [state])

    with pytest.raises(ValueError, match="不能低于不可调整的固定收款 10.00 元"):
        await service.adjust(
            state["contract"].id,
            {
                "expected_revision": state["revision"],
                "reason": "测试固定收款保护",
                "orders": [
                    {"order_id": order_a_id, "paid_amount": Decimal("9.00")},
                    {"order_id": order_b_id, "paid_amount": Decimal("101.00")},
                ],
                "contract_unallocated_amount": Decimal("0.00"),
            },
            uuid4(),
        )

    assert db.flush.await_count == 0


@pytest.mark.asyncio
async def test_adjust_can_reduce_existing_overcollection_to_fixed_amount(monkeypatch):
    state, order_a_id, order_b_id = make_state()
    state["contract_total"] = Decimal("300.00")
    state["contract_paid"] = Decimal("210.00")
    state["contract_unpaid"] = Decimal("90.00")
    state["contract"].paid_amount = Decimal("210.00")
    state["contract"].unpaid_amount = Decimal("90.00")
    order_a = state["orders"][0]
    order_a["total_amount"] = order_a["document"].total_amount = Decimal("100.00")
    order_a["paid_amount"] = order_a["document"].paid_amount = Decimal("160.00")
    order_a["unpaid_amount"] = order_a["document"].unpaid_amount = Decimal("0.00")
    order_a["fixed_paid_amount"] = Decimal("100.00")
    order_b = state["orders"][1]
    order_b["total_amount"] = order_b["document"].total_amount = Decimal("200.00")

    updated_state = make_updated_state(
        state,
        order_a_id,
        order_b_id,
        order_targets={order_a_id: Decimal("100.00"), order_b_id: Decimal("110.00")},
        payment_targets=[
            {order_b_id: Decimal("60.00")},
            {order_b_id: Decimal("50.00")},
        ],
    )
    updated_state.update(
        contract_total=Decimal("300.00"),
        contract_paid=Decimal("210.00"),
        contract_unpaid=Decimal("90.00"),
    )
    service, db, _ = make_service(monkeypatch, [state, updated_state])
    service.repo.get_contract_paid_sum.return_value = Decimal("210.00")
    service._contract_total.return_value = Decimal("300.00")

    result = await service.adjust(
        state["contract"].id,
        {
            "expected_revision": state["revision"],
            "reason": "将订单超收退回固定收款额",
            "orders": [
                {"order_id": order_a_id, "paid_amount": Decimal("100.00")},
                {"order_id": order_b_id, "paid_amount": Decimal("110.00")},
            ],
            "contract_unallocated_amount": Decimal("0.00"),
        },
        uuid4(),
    )

    assert [row["paid_amount"] for row in result["plan"]["orders"]] == ["100.00", "110.00"]
    assert state["orders"][0]["document"].paid_amount == Decimal("100.00")
    assert state["orders"][1]["document"].paid_amount == Decimal("110.00")
    assert db.flush.await_count == 1


@pytest.mark.asyncio
async def test_adjust_rejects_stale_revision_without_writing(monkeypatch):
    state, order_a_id, order_b_id = make_state()
    service, db, _ = make_service(monkeypatch, [state])

    with pytest.raises(AllocationRevisionConflict):
        await service.adjust(
            state["contract"].id,
            {
                "expected_revision": "c" * 64,
                "reason": "测试版本冲突",
                "orders": [
                    {"order_id": order_a_id, "paid_amount": Decimal("55.00")},
                    {"order_id": order_b_id, "paid_amount": Decimal("55.00")},
                ],
                "contract_unallocated_amount": Decimal("0.00"),
            },
            uuid4(),
        )

    assert db.flush.await_count == 0


@pytest.mark.asyncio
async def test_adjust_single_receipt_locks_other_receipts(monkeypatch):
    state, first, second = make_state()
    updated = make_updated_state(state, first, second)
    service, db, _ = make_service(monkeypatch, [state, state, updated])
    target, other = state["receipts"]
    plan = await service.get_plan(state["contract"].id, target["payment_id"])
    assert plan["revision"] != state["revision"]
    assert len(plan["payments"]) == 1
    await service.adjust(state["contract"].id, {
        "payment_id": target["payment_id"], "expected_revision": plan["revision"],
        "reason": "单笔核销", "contract_unallocated_amount": Decimal("0"),
        "orders": [{"order_id": first, "paid_amount": Decimal("35")},
                   {"order_id": second, "paid_amount": Decimal("75")}],
    }, uuid4())
    assert [(a.document_id, a.allocated_amount) for a in other["payment"].allocations] == [(second, 50)]
    assert sorted(a.allocated_amount for a in target["payment"].allocations) == [-25, 25, 60]
