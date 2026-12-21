"""Aerial receipt reconciliation uses disposable PostgreSQL schemas only."""

import os
from datetime import date
from decimal import Decimal
from uuid import UUID, uuid4

import pytest
import pytest_asyncio
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

import app.main  # noqa: F401 - register complete model graph
from app.models.aerial import (
    AerialDailyLedger,
    AerialLedgerSettlement,
    AerialReceiptMatch,
    AerialReceiptRefund,
    AerialVehicle,
)
from app.models.bank_ledger import BankLedgerEntry
from app.models.base import Base
from app.models.company_account import CompanyAccount
from app.models.user import User
from app.services.aerial_receipt_service import AerialReceiptService


pytestmark = pytest.mark.asyncio


@pytest_asyncio.fixture
async def receipt_db():
    url = os.getenv("EXPENDITURE_TEST_URL")
    if not url:
        if os.getenv("CI_REQUIRE_DATABASE_TESTS") == "1":
            pytest.fail("missing isolated PostgreSQL test URL")
        pytest.skip("requires explicitly isolated PostgreSQL")
    schema = "aerial_receipt_" + uuid4().hex
    engine = create_async_engine(url, connect_args={"server_settings": {"search_path": schema}})
    try:
        async with engine.begin() as conn:
            await conn.execute(text(f'CREATE SCHEMA "{schema}"'))
            await conn.run_sync(Base.metadata.create_all)
        async with AsyncSession(engine, expire_on_commit=False) as db:
            actor = User(username="aerial-receipt-" + uuid4().hex, password_hash="test-hash")
            account = CompanyAccount(name="收款测试账户" + uuid4().hex[:8], account_type="bank")
            vehicle = AerialVehicle(plate_number="RT" + uuid4().hex[:6], vehicle_name="收款测试高空车")
            db.add_all([actor, account, vehicle])
            await db.flush()
            db.add(BankLedgerEntry(
                account_id=account.id,
                entry_type="opening_balance",
                direction="opening",
                entry_date=date(2026, 1, 1),
                amount=Decimal("0.00"),
                summary="期初余额",
            ))
            ledgers = []
            for index, amount in enumerate((800, 700, 900), start=1):
                from app.models.aerial import AerialPersonnel

                person = AerialPersonnel(name=f"参与人{index}")
                db.add(person)
                await db.flush()
                ledger = AerialDailyLedger(
                    ledger_no=f"AR-{uuid4().hex[:12]}",
                    work_date=date(2026, 12, index),
                    aerial_vehicle_id=vehicle.id,
                    personnel_id=person.id,
                    work_location="测试现场",
                    receivable_amount=Decimal(str(amount)),
                    final_amount=Decimal(str(amount)),
                    received_amount=Decimal("0.00"),
                    unpaid_amount=Decimal(str(amount)),
                    settlement_type="separate",
                    payment_status="unpaid",
                )
                db.add(ledger)
                ledgers.append(ledger)
            entry = BankLedgerEntry(
                account_id=account.id,
                entry_type="manual",
                direction="income",
                entry_date=date(2026, 12, 18),
                amount=Decimal("2000.00"),
                category="主营业务收入",
                summary="已有客户回款",
                counterparty_name="测试客户",
            )
            db.add(entry)
            await db.flush()
            ids = {"actor": actor.id, "account": account.id, "entry": entry.id, "ledgers": [row.id for row in ledgers]}
            await db.commit()
        yield engine, ids
    finally:
        async with engine.begin() as conn:
            await conn.execute(text(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE'))
        await engine.dispose()


async def test_split_existing_cash_across_jobs_and_reverse_without_touching_cash(receipt_db):
    engine, ids = receipt_db
    request_id = uuid4()
    allocations = [
        {"ledger_id": ids["ledgers"][0], "amount": Decimal("800.00")},
        {"ledger_id": ids["ledgers"][1], "amount": Decimal("700.00")},
        {"ledger_id": ids["ledgers"][2], "amount": Decimal("500.00")},
    ]
    async with AsyncSession(engine, expire_on_commit=False) as db, db.begin():
        actor = await db.get(User, ids["actor"])
        service = AerialReceiptService(db, actor)
        preview = await service.preview(ids["entry"], allocations)
        assert preview["total_requested"] == "2000.00"
        assert preview["cash_remaining_after"] == "0.00"
        result = await service.match(
            ids["entry"], allocations, request_id=request_id, version=preview["version"], reason="按银行回款凭证分配",
        )
        assert len(result["matches"]) == 3
        assert not result["idempotent"]
        repeated = await service.match(
            ids["entry"], allocations, request_id=request_id, version=preview["version"], reason="按银行回款凭证分配",
        )
        assert repeated["idempotent"]
        from app.services.bank_receipt_service import BankReceiptService
        with pytest.raises(ValueError, match="高空作业"):
            await BankReceiptService(db).link(ids["entry"], uuid4(), None,
                expected_amount=Decimal("2000.00"), expected_date=date(2026, 12, 18), created_by=ids["actor"])
        rows = (await db.execute(select(AerialDailyLedger).where(AerialDailyLedger.id.in_(ids["ledgers"])))).scalars().all()
        rows_by_id = {row.id: row for row in rows}
        assert [rows_by_id[key].received_amount for key in ids["ledgers"]] == [800, 700, 500]
        assert [rows_by_id[key].unpaid_amount for key in ids["ledgers"]] == [0, 0, 400]
        bank_entry = await db.get(BankLedgerEntry, ids["entry"])
        assert bank_entry.amount == Decimal("2000.00")
        assert await db.scalar(select(func.count()).select_from(BankLedgerEntry).where(BankLedgerEntry.entry_type == "manual")) == 1
        third = result["matches"][2]
        target = await db.get(AerialDailyLedger, ids["ledgers"][2])
        original = target.received_amount
        target.received_amount = Decimal("0")
        await db.flush()
        with pytest.raises(ValueError, match="有效结算合计"):
            await service.reverse(UUID(third["id"]), reason="核对异常实收")
        target.received_amount = original
        await db.flush()
        reversed_match = await service.reverse(UUID(third["id"]), reason="核对后撤销第三项分配")
        assert reversed_match["match"]["status"] == "reversed"
        assert await db.scalar(select(AerialLedgerSettlement.amount).where(
            AerialLedgerSettlement.id == UUID(third["settlement_id"])
        )) == Decimal("500.00")
        reversed_settlement = await db.get(AerialLedgerSettlement, UUID(third["settlement_id"]))
        assert reversed_settlement.is_voided is True
        assert bank_entry.amount == Decimal("2000.00")
        third_ledger = await db.get(AerialDailyLedger, ids["ledgers"][2])
        assert third_ledger.received_amount == 0
        assert third_ledger.unpaid_amount == 900


async def test_link_existing_settlement_does_not_increase_receivable_again(receipt_db):
    engine, ids = receipt_db
    async with AsyncSession(engine, expire_on_commit=False) as db, db.begin():
        ledger = await db.get(AerialDailyLedger, ids["ledgers"][0])
        ledger.received_amount = Decimal("800.00")
        ledger.unpaid_amount = Decimal("0.00")
        ledger.payment_status = "paid"
        settlement = AerialLedgerSettlement(ledger_id=ledger.id, amount=Decimal("800.00"), remark="历史结算")
        db.add(settlement)
        await db.flush()
        actor = await db.get(User, ids["actor"])
        service = AerialReceiptService(db, actor)
        allocations = [{"ledger_id": ledger.id, "settlement_id": settlement.id, "amount": Decimal("800.00")}]
        preview = await service.preview(ids["entry"], allocations)
        assert preview["allocations"][0]["mode"] == "linked_settlement"
        await service.match(
            ids["entry"], allocations, request_id=uuid4(), version=preview["version"], reason="关联已有结算",
        )
        await db.refresh(ledger)
        assert ledger.received_amount == Decimal("800.00")
        assert await db.scalar(select(func.count()).select_from(AerialLedgerSettlement)) == 1
        assert await db.scalar(select(func.count()).select_from(AerialReceiptMatch).where(AerialReceiptMatch.status == "active")) == 1


async def test_match_rejects_overflow_and_included_or_free_work(receipt_db):
    engine, ids = receipt_db
    async with AsyncSession(engine, expire_on_commit=False) as db, db.begin():
        service = AerialReceiptService(db)
        too_much = [{"ledger_id": ids["ledgers"][0], "amount": Decimal("800.01")}]
        with pytest.raises(ValueError, match="可匹配余额"):
            await service.preview(ids["entry"], too_much)
        ledger = await db.get(AerialDailyLedger, ids["ledgers"][0])
        ledger.settlement_type = "included_in_order"
        await db.flush()
        with pytest.raises(ValueError, match="免费或并入订单"):
            await service.preview(ids["entry"], [{"ledger_id": ledger.id, "amount": Decimal("100.00")}])


async def test_register_new_receipt_creates_cash_and_settlements_atomically(receipt_db):
    engine, ids = receipt_db
    request_id = uuid4()
    allocations = [
        {"ledger_id": ids["ledgers"][0], "amount": Decimal("800.00")},
        {"ledger_id": ids["ledgers"][1], "amount": Decimal("700.00")},
        {"ledger_id": ids["ledgers"][2], "amount": Decimal("500.00")},
    ]
    async with AsyncSession(engine, expire_on_commit=False) as db, db.begin():
        actor = await db.get(User, ids["actor"])
        service = AerialReceiptService(db, actor)
        preview = await service.preview_new_receipt(
            ids["account"], date(2026, 12, 18), Decimal("2000.00"), allocations,
        )
        assert preview["cash_remaining_after"] == "0.00"
        result = await service.create_new_receipt(
            account_id=ids["account"],
            entry_date=date(2026, 12, 18),
            amount=Decimal("2000.00"),
            allocations=allocations,
            request_id=request_id,
            version=preview["version"],
            reason="新收款与作业结算同事务",
            counterparty_name="测试客户",
            summary="高空作业收款",
        )
        assert result["bank_entry_created"] is True
        assert len(result["matches"]) == 3
        entry = await db.get(BankLedgerEntry, UUID(result["bank_entry_id"]))
        assert entry.direction == "income" and entry.amount == Decimal("2000.00")
        assert await db.scalar(select(func.count()).select_from(BankLedgerEntry).where(BankLedgerEntry.entry_type == "manual")) == 2
        ledgers = (await db.execute(select(AerialDailyLedger).where(AerialDailyLedger.id.in_(ids["ledgers"])))).scalars().all()
        rows = {row.id: row for row in ledgers}
        assert [rows[key].received_amount for key in ids["ledgers"]] == [800, 700, 500]
        assert [rows[key].unpaid_amount for key in ids["ledgers"]] == [0, 0, 400]
        retry = await service.create_new_receipt(
            account_id=ids["account"],
            entry_date=date(2026, 12, 18),
            amount=Decimal("2000.00"),
            allocations=allocations,
            request_id=request_id,
            version=preview["version"],
            reason="新收款与作业结算同事务",
            counterparty_name="测试客户",
            summary="高空作业收款",
        )
        assert retry["idempotent"] is True
        assert await db.scalar(select(func.count()).select_from(BankLedgerEntry).where(BankLedgerEntry.entry_type == "manual")) == 2


async def test_partial_refunds_reduce_only_the_matched_settlement_and_keep_cash_audit(receipt_db):
    engine, ids = receipt_db
    match_request = uuid4()
    allocations = [{"ledger_id": ids["ledgers"][0], "amount": Decimal("800.00")}]
    async with AsyncSession(engine, expire_on_commit=False) as db, db.begin():
        actor = await db.get(User, ids["actor"])
        service = AerialReceiptService(db, actor)
        preview = await service.preview(ids["entry"], allocations)
        matched = await service.match(
            ids["entry"], allocations, request_id=match_request,
            version=preview["version"], reason="原收款入账",
        )
        match_id = UUID(matched["matches"][0]["id"])
        refund_preview = await service.preview_refund(
            match_id, ids["account"], date(2026, 12, 18), Decimal("200.00"),
        )
        first = await service.register_refund(
            match_id,
            account_id=ids["account"],
            entry_date=date(2026, 12, 18),
            amount=Decimal("200.00"),
            request_id=uuid4(),
            version=refund_preview["version"],
            reason="部分退款一",
            counterparty_name="测试客户",
        )
        assert first["idempotent"] is False
        settlement = await db.get(AerialLedgerSettlement, UUID(matched["matches"][0]["settlement_id"]))
        ledger = await db.get(AerialDailyLedger, ids["ledgers"][0])
        assert settlement.amount == Decimal("600.00")
        assert ledger.received_amount == Decimal("600.00")
        assert ledger.unpaid_amount == Decimal("200.00")

        next_preview = await service.preview_refund(
            match_id, ids["account"], date(2026, 12, 18), Decimal("100.00"),
        )
        second_request = uuid4()
        second = await service.register_refund(
            match_id,
            account_id=ids["account"],
            entry_date=date(2026, 12, 18),
            amount=Decimal("100.00"),
            request_id=second_request,
            version=next_preview["version"],
            reason="部分退款二",
            counterparty_name="测试客户",
        )
        assert second["idempotent"] is False
        assert settlement.amount == Decimal("500.00")
        assert ledger.received_amount == Decimal("500.00")
        assert ledger.unpaid_amount == Decimal("300.00")
        assert await db.scalar(select(func.count()).select_from(AerialReceiptRefund)) == 2
        assert await db.scalar(select(func.sum(BankLedgerEntry.amount)).where(
            BankLedgerEntry.entry_type == "manual", BankLedgerEntry.direction == "expense",
        )) == Decimal("300.00")
        with pytest.raises(ValueError, match="最多可退款"):
            await service.preview_refund(
                match_id, ids["account"], date(2026, 12, 18), Decimal("501.00"),
            )
        with pytest.raises(ValueError, match="已有退款记录"):
            await service.reverse(match_id, reason="错误地试图整笔撤销")

        retry = await service.register_refund(
            match_id,
            account_id=ids["account"],
            entry_date=date(2026, 12, 18),
            amount=Decimal("100.00"),
            request_id=second_request,
            version=next_preview["version"],
            reason="部分退款二",
            counterparty_name="测试客户",
        )
        assert retry["idempotent"] is True
        assert await db.scalar(select(func.count()).select_from(BankLedgerEntry).where(
            BankLedgerEntry.entry_type == "manual", BankLedgerEntry.direction == "expense",
        )) == 2
