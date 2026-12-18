"""P1 checks in an isolated local PostgreSQL schema, rolled back after each test."""

import os
import uuid
from datetime import datetime

import pytest
import pytest_asyncio
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

import app.main  # noqa: F401 - register relationship targets as in the application
from app.models.aerial import (
    AerialDailyLedger,
    AerialLedgerSettlement,
    AerialPersonnel,
    AerialVehicle,
    Base,
)
from app.services.aerial_service import AerialService

pytestmark = pytest.mark.asyncio


@pytest_asyncio.fixture
async def aerial():
    name = os.getenv("AERIAL_TEST_DB")
    if not name:
        if os.getenv("CI_REQUIRE_DATABASE_TESTS") == "1":
            url = os.environ["EXPENDITURE_TEST_URL"]
        else:
            pytest.skip("set AERIAL_TEST_DB to a local adcraft_p1_test_* database")
    else:
        assert name.startswith("adcraft_p1_test_") and name.replace("_", "").isalnum()
        url = f"postgresql+asyncpg:///{name}?host=/tmp"
    engine = create_async_engine(url)
    try:
        async with engine.connect() as conn:
            schema = "p1_" + uuid.uuid4().hex
            await conn.execute(text(f"CREATE SCHEMA {schema}"))
            await conn.execute(text(f"SET LOCAL search_path TO {schema}"))
            await conn.run_sync(Base.metadata.create_all)
            async with AsyncSession(conn, expire_on_commit=False) as db:
                v = AerialVehicle(plate_number="TEST", vehicle_name="test")
                p = AerialPersonnel(name="test")
                db.add_all([v, p])
                await db.flush()
                yield (
                    AerialService(db),
                    {
                        "aerial_vehicle_id": str(v.id),
                        "personnel_id": str(p.id),
                        "work_date": "2026-12-01",
                        "work_location": "test",
                    },
                )
    finally:
        await engine.dispose()


async def test_preview_and_pagination(aerial):
    svc, base = aerial
    base["work_date"] = datetime(2026, 12, 1)
    # Synthetic amounts match the audited group counts and totals, not individual invoices.
    settled = [600] * 20 + [2600]
    correct = [800] * 5 + [700]
    stale = [790] * 59 + [840]
    for i, amount in enumerate(settled + correct + stale):
        paid = amount if i < 21 else 0
        svc.db.add(
            AerialDailyLedger(
                **base,
                ledger_no=str(i),
                receivable_amount=amount,
                final_amount=amount,
                received_amount=paid,
                unpaid_amount=amount - paid,
                settlements=[AerialLedgerSettlement(amount=paid)] if paid else [],
                gross_profit=paid,
                estimated_profit=amount if i < 27 else 0,
                payment_status="paid" if paid else "unpaid",
            )
        )
    await svc.db.flush()
    for page, size in [(1, 20), (3, 20), (1, 100), (8, 20)]:
        report = await svc.get_report_receivables(page, size)
        assert (report["total"], report["total_unpaid"]) == (66, 52150)
    preview = await svc.preview_profits()
    assert {int(row["ledger_no"]) for row in preview["items"]} == set(range(27, 87))
    assert not preview["conflicts"]
    assert preview["estimated_delta"] == 47450
    assert preview["estimated_after"] == 66750
    assert preview["gross_after"] == 14600
    assert not svc.db.dirty
    assert await svc.preview_profits() == preview
    assert (
        await svc.db.scalar(
            text("select sum(estimated_profit) from aerial_daily_ledgers")
        )
        == 19300
    )
    for i in range(105):
        svc.db.add(
            AerialDailyLedger(
                **base,
                ledger_no=f"extra{i}",
                customer_name="extra",
                final_amount=10,
                unpaid_amount=10,
                payment_status="free" if i == 104 else "unpaid",
            )
        )
    await svc.db.flush()
    ids = []
    for page in (1, 2):
        report = await svc.get_report_receivables(page, 100, customer_name="extra")
        assert (report["total"], report["total_unpaid"]) == (104, 1040)
        ids.extend(item["id"] for item in report["items"])
    assert len(set(ids)) == 104
    daily = await svc.get_report_daily("2026-12-01")
    assert len(daily["ledgers"]) == daily["trip_count"] == 192
    assert daily["unpaid"] == 52150 + 1040


async def test_mutations(aerial, monkeypatch):
    from app.core.config import settings

    monkeypatch.setattr(settings, "AERIAL_COST_LINK_ENABLED", True)
    svc, base = aerial
    a, b = [
        (await svc.create_ledger(dict(base, receivable_amount=100)))["id"]
        for _ in range(2)
    ]
    assert (await svc.update_ledger(a, {"receivable_amount": 120}))[
        "estimated_profit"
    ] == 120
    cost = {
        "aerial_vehicle_id": base["aerial_vehicle_id"],
        "cost_date": base["work_date"],
        "cost_type": "fuel",
        "amount": 30,
        "ledger_id": a,
    }
    with pytest.raises(ValueError, match="同一车辆"):
        await svc.create_cost(dict(cost, aerial_vehicle_id=str(uuid.uuid4())))
    c = (await svc.create_cost(cost))["id"]
    assert (await svc.get_ledger(a))["gross_profit"] == 0
    await svc.review_detail("aerial", uuid.UUID(c), "approved")
    assert (await svc.get_ledger(a))["gross_profit"] == -30
    with pytest.raises(ValueError, match="关联"):
        await svc.delete_ledger(a)
    await svc.update_cost(c, {"amount": 40})
    await svc.review_detail("aerial", uuid.UUID(c), "approved")
    assert (await svc.get_ledger(a))["estimated_profit"] == 80
    with pytest.raises(ValueError, match="同一车辆"):
        await svc.update_cost(c, {"aerial_vehicle_id": str(uuid.uuid4())})
    await svc.update_cost(c, {"ledger_id": b})
    await svc.review_detail("aerial", uuid.UUID(c), "approved")
    assert not (await svc.preview_profits())["items"]
    assert (await svc.get_ledger(a))["estimated_profit"] == 120
    assert (await svc.get_ledger(b))["estimated_profit"] == 60
    await svc.update_cost(c, {"ledger_id": None})
    await svc.review_detail("aerial", uuid.UUID(c), "approved")
    assert (await svc.get_ledger(b))["estimated_profit"] == 100
    await svc.update_cost(c, {"ledger_id": a})
    await svc.review_detail("aerial", uuid.UUID(c), "approved")
    await svc.delete_cost(c)
    assert (await svc.get_ledger(a))["gross_profit"] == 0
    e = await svc.create_expense(
        {
            "ledger_id": a,
            "personnel_id": base["personnel_id"],
            "amount": 10,
            "expense_date": base["work_date"],
            "expense_type": "fuel",
        }
    )
    assert e["ledger_no"] and e["plate_number"] == "TEST"
    with pytest.raises(ValueError, match="审核"):
        await svc.reimburse_expense(e["id"])
    await svc.review_detail("advance", uuid.UUID(e["id"]), "approved")
    await svc.reimburse_expense(e["id"])
    assert (await svc.get_ledger(a))["estimated_profit"] == 110
    await svc.settle_ledger(a, {"amount": 80})
    s = (await svc.list_settlements(a))[0]
    assert (await svc.delete_settlement(a, s["id"]))["gross_profit"] == -10
    assert (await svc.preview_profits())["items"] == []


async def test_direct_input_and_detail_guards(aerial, monkeypatch):
    from app.core.config import settings

    svc, base = aerial
    a = (
        await svc.create_ledger(
            dict(
                base,
                receivable_amount=100,
                received_amount=10,
                personnel_wage_amount=20,
                vehicle_direct_cost=5,
            )
        )
    )["id"]
    wage = {
        "personnel_id": base["personnel_id"],
        "ledger_id": a,
        "final_wage_amount": 30,
    }
    with pytest.raises(ValueError, match="工资与明细"):
        await svc.create_wage(wage.copy())
    await svc.settle_ledger(a, {"amount": 10.25})
    settlement = (await svc.list_settlements(a))[0]
    result = await svc.delete_settlement(a, settlement["id"])
    assert (
        result["received_amount"],
        result["estimated_profit"],
        result["gross_profit"],
    ) == (10, 75, -15)
    assert len((await svc.preview_profits())["conflicts"]) == 1
    b = (await svc.create_ledger(dict(base, receivable_amount=120)))["id"]
    await svc.create_wage(dict(wage, ledger_id=b))
    assert (await svc.get_ledger(b))["estimated_profit"] == 90
    with pytest.raises(ValueError, match="工资明细"):
        await svc.update_ledger(b, {"personnel_wage_amount": 0})
    monkeypatch.setattr(settings, "AERIAL_COST_LINK_ENABLED", False)
    cost = {
        "aerial_vehicle_id": base["aerial_vehicle_id"],
        "cost_date": base["work_date"],
        "cost_type": "fuel",
        "amount": 15,
    }
    with pytest.raises(ValueError, match="暂未开启"):
        await svc.create_cost(dict(cost, ledger_id=b))
    assert (await svc.create_cost(dict(cost, ledger_id="", payer_id="")))[
        "ledger_id"
    ] is None
    assert (await svc.get_ledger(b))["estimated_profit"] == 90


async def test_preview_http_and_summaries(aerial):
    from types import SimpleNamespace

    from fastapi import FastAPI
    from httpx import ASGITransport, AsyncClient

    from app.api import aerial as routes
    from app.core.database import get_db
    from app.core.deps import get_current_user

    svc, base = aerial
    today = datetime.now().date().isoformat()
    base["work_date"] = today
    await svc.create_ledger(
        dict(
            base,
            receivable_amount=120,
            received_amount=50,
            personnel_wage_amount=15,
            discount_amount=5,
        )
    )
    await svc.create_ledger(
        dict(base, receivable_amount=10, settlement_type="included_in_order")
    )
    app = FastAPI()
    for router in (routes.profit_router, routes.report_router, routes.ledger_router):
        app.include_router(router)
    permissions = [
        SimpleNamespace(code="aerial:read"),
        SimpleNamespace(code="resource_center:read"),
    ]
    user = SimpleNamespace(roles=[SimpleNamespace(permissions=permissions)])
    app.dependency_overrides[get_db] = lambda: svc.db
    app.dependency_overrides[get_current_user] = lambda: user
    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        path = "/aerial/profit-checks/preview"
        assert (await client.post(path)).status_code == 403
        permissions.append(SimpleNamespace(code="aerial:finance"))
        preview = (await client.post(path)).json()["data"]
        assert preview["items"] == []
        assert preview["gross_after"] == 35
        assert (
            await client.post("/aerial/profit-checks/test/apply")
        ).status_code == 404
        path = "/aerial/reports/receivables"
        report = (
            await client.get(path, params={"date_from": today, "date_to": today})
        ).json()["data"]
        assert report["total_unpaid"] == 65
        assert (await client.get(path, params={"date_to": "2000-01-01"})).json()[
            "data"
        ]["total"] == 0
        filtered = (
            await client.get(
                "/aerial/ledgers", params={"aerial_vehicle_id": str(uuid.uuid4())}
            )
        ).json()["data"]
        assert filtered["total"] == filtered["summary"]["trip_count"] == 0
    dashboard = await svc.get_dashboard_overview()
    for summary in (
        dashboard["today"],
        dashboard["monthly"],
        await svc.get_report_daily(today),
        await svc.get_report_monthly(today[:7]),
    ):
        assert summary["unpaid"] == 65
        assert summary["gross_profit"] == 35
        assert summary["estimated_profit"] == preview["estimated_after"]


async def test_attendance_month_and_stable_pages(aerial):
    from datetime import date

    from app.models.aerial import AerialAttendanceRecord

    svc, _ = aerial
    for i in range(1, 103):
        vehicle = AerialVehicle(plate_number=f"V{i}", vehicle_name="test")
        svc.db.add(vehicle)
        await svc.db.flush()
        svc.db.add(
            AerialAttendanceRecord(
                id=uuid.UUID(int=i),
                vehicle_id=vehicle.id,
                target_type="vehicle",
                att_date=date(2026, 6 if i <= 101 else 7, 1),
            )
        )
    await svc.db.flush()
    ids = []
    for page in (1, 2):
        rows, total = await svc.list_attendance(
            target_type="vehicle",
            date_from="2026-06-01",
            date_to="2026-06-30",
            page=page,
            page_size=100,
        )
        assert total == 101
        ids.extend(uuid.UUID(r["id"]).int for r in rows)
    assert ids == list(range(101, 0, -1))


async def test_p2_people(aerial):
    from datetime import date

    from app.models.employee import Employee
    from app.models.vehicle import VehicleDriver
    from app.services.vehicle_people import (
        assign,
        bind,
        close_assignments,
        history,
        options,
    )

    svc, job = aerial
    db = svc.db
    emp = Employee(name="P2", employee_no="P2", phone="private")
    db.add(emp)
    await db.flush()
    assert set((await options(db, "P2"))[0]) == {"id", "name", "employee_no"}
    with pytest.raises(ValueError):
        await svc.create_personnel({"name": "P2"})
    ext = await svc.create_personnel({"name": "external", "is_external": True})
    assert not ext["employee_id"]
    data = {"name": "P2", "employee_id": str(emp.id)}
    person = await svc.create_personnel(data.copy())
    with pytest.raises(ValueError):
        await svc.create_personnel(data.copy())
    driver = {"employee_id": emp.id}
    await bind(db, VehicleDriver, driver)
    assert driver["hr_employee_id"] == emp.id
    args = {
        "employee_id": emp.id,
        "aerial_vehicle_id": uuid.UUID(job["aerial_vehicle_id"]),
        "start_date": date(2025, 1, 1),
        "role": "operator",
    }
    await assign(db, args)
    with pytest.raises(ValueError):
        await assign(db, args)
    await assign(db, dict(args, role="driver"))
    assert len(await history(db, employee_id=emp.id)) == 2
    emp.employment_status = "resigned"
    await close_assignments(db, emp.id, date(2026, 1, 1))
    assert not await history(db, employee_id=emp.id, effective_date=date(2026, 1, 1))
    with pytest.raises(ValueError):
        await svc.create_ledger(dict(job, personnel_id=person["id"]))


async def test_p2_lifecycle(aerial):
    from datetime import date

    from app.models.employee import Employee
    from app.models.vehicle import Vehicle
    from app.services.employee_service import EmployeeService
    from app.services.vehicle_people import assign, history
    from app.services.vehicle_service import VehicleService

    svc, job = aerial
    db = svc.db
    fleet = VehicleService(db)
    person = Employee(name="local", employee_no="local")
    vehicle = Vehicle(plate_number="local", vehicle_name="test", vehicle_type="other")
    db.add_all([person, vehicle])
    await db.flush()
    driver = await fleet.create_driver(
        {"driver_name": "local", "employee_id": str(person.id)}
    )
    assert driver["employee_id"] == str(person.id)
    with pytest.raises(ValueError):
        await fleet.create_driver(
            {"driver_name": "local", "employee_id": str(person.id)}
        )
    with pytest.raises(ValueError):
        await fleet.create_driver(
            {
                "driver_name": "outside",
                "employee_id": str(person.id),
                "is_external": True,
            }
        )
    assert not (
        await fleet.create_driver({"driver_name": "outside", "is_external": True})
    )["employee_id"]
    operator = await svc.create_personnel(
        {"name": "local", "employee_id": str(person.id)}
    )
    assert operator["employee_id"] == driver["employee_id"]
    args = {"employee_id": person.id, "start_date": date(2024, 1, 1), "role": "driver"}
    await assign(db, dict(args, vehicle_id=vehicle.id))
    await assign(
        db,
        dict(
            args,
            aerial_vehicle_id=uuid.UUID(job["aerial_vehicle_id"]),
            start_date=date(2030, 1, 1),
        ),
    )
    await EmployeeService(db).update_employee(
        person.id,
        {"employment_status": "resigned", "resignation_date": date(2025, 1, 1)},
    )
    rows = await history(db, employee_id=person.id)
    assert (
        len(rows) == 2
        and rows[0]["cancelled"]
        and rows[1]["end_date"] == date(2024, 12, 31)
    )
    with pytest.raises(ValueError, match="离职"):
        await fleet.create_dispatch(
            {"vehicle_id": str(vehicle.id), "driver_id": driver["id"]}
        )
    with pytest.raises(ValueError, match="离职"):
        await svc.create_ledger(dict(job, personnel_id=operator["id"]))


async def test_p2_options_http(aerial):
    from types import SimpleNamespace as N

    from fastapi import FastAPI
    from httpx import ASGITransport, AsyncClient

    from app.api import employees, vehicle_people
    from app.core.database import get_db
    from app.core.deps import get_current_user
    from app.models.employee import Employee

    db = aerial[0].db
    db.add(
        Employee(
            name="only",
            employee_no="p2_search",
            phone="private",
            bank_account="private",
        )
    )
    await db.flush()
    api = FastAPI()
    api.include_router(vehicle_people.router)
    api.include_router(employees.router)
    permissions = [N(code="vehicle:create")]
    user = N(roles=[N(permissions=permissions)])
    api.dependency_overrides[get_db] = lambda: db
    api.dependency_overrides[get_current_user] = lambda: user
    async with AsyncClient(
        transport=ASGITransport(app=api), base_url="http://test"
    ) as client:
        path = "/employees/vehicle-options?keyword=p2_search"
        assert (await client.get(path)).status_code == 403
        permissions.append(N(code="resource_center:read"))
        result = (await client.get(path)).json()["data"]
        assert len(result) == 1 and set(result[0]) == {"id", "name", "employee_no"}
        assert (await client.get("/employee-vehicle-assignments")).status_code == 403
        assert (
            await client.post("/employee-vehicle-assignments", json={})
        ).status_code == 403
        from app.models.user import User

        account = User(username="p2_admin", password_hash="disabled", real_name="test")
        db.add(account)
        await db.flush()
        permissions.append(N(code="system:super_admin"))
        user.id = account.id
        user.real_name = account.real_name
        path = "/employee-vehicle-assignments"
        payload = {
            "employee_id": result[0]["id"],
            "aerial_vehicle_id": aerial[1]["aerial_vehicle_id"],
            "start_date": "2024-01-01",
            "role": "driver",
            "reason": "test",
            "request_id": str(uuid.uuid4()),
        }
        response = await client.post(path, json=payload)
        assert response.status_code == 200, response.text
        assert (await client.post(path, json=payload)).json() == response.json()
        assert (
            await client.post(path, json=dict(payload, role="assistant"))
        ).status_code == 409
        endpoint = path + "/" + response.json()["data"]["id"]
        change = {
            "end_date": "2025-01-01",
            "expected_version": 1,
            "reason": "test",
            "request_id": str(uuid.uuid4()),
        }
        assert (await client.patch(endpoint, json=change)).json()["data"][
            "version"
        ] == 2
        assert (await client.patch(endpoint, json=change)).json()["data"][
            "version"
        ] == 2
        assert (
            await client.patch(
                endpoint, json=dict(change, request_id=str(uuid.uuid4()))
            )
        ).status_code == 409
        info = (await client.get("/employees/" + payload["employee_id"])).json()["data"]
        assert len(info["vehicle_assignments"]) == 1


async def test_p2_legacy_binding(aerial):
    from types import SimpleNamespace as N

    from fastapi import HTTPException

    from app.models.employee import Employee

    svc, _job = aerial
    db = svc.db
    legacy = AerialPersonnel(name="legacy")
    person = Employee(name="employee", employee_no="legacy")
    db.add_all([legacy, person])
    await db.flush()
    pid = str(legacy.id)
    unchanged = await svc.update_personnel(
        pid, {"is_external": False, "employee_id": "", "remark": "test"}
    )
    assert unchanged["employee_id"] is None
    svc.current_user = N(roles=[])
    with pytest.raises(HTTPException) as error:
        await svc.update_personnel(pid, {"employee_id": str(person.id)})
    assert error.value.status_code == 403
    svc.current_user = None
    linked = await svc.update_personnel(pid, {"employee_id": str(person.id)})
    assert linked["id"] == pid and linked["employee_id"] == str(person.id)
    with pytest.raises(ValueError):
        await svc.update_personnel(pid, {"employee_id": None})
    assert (await svc.get_personnel(pid))["employee_id"] == str(person.id)


async def test_p4_match(aerial):
    from datetime import date
    from decimal import Decimal
    from types import SimpleNamespace

    from fastapi import HTTPException

    from app.api.vehicle_links import Match, Preview, Void, board
    from app.models.payable import PayablePayment
    from app.models.payment import Expense
    from app.models.vehicle import Vehicle, VehicleFuelRecord
    from app.models.vehicle_finance import allocations as A
    from app.repositories.vehicle_report_repo import VehicleReportRepository
    from app.services import vehicle_links as v
    from app.services.vehicle_finance_service import VehicleFinanceService

    svc, _base = aerial
    db = svc.db
    car = Vehicle(plate_number="T", vehicle_name="T", vehicle_type="van")
    e = Expense(expense_no="T", amount=1000, payable_amount=1000)
    db.add_all([car, e])
    await db.flush()
    payment = PayablePayment(
        payment_no="p",
        source_id=e.id,
        source_type="expense",
        amount=400,
        payment_method="cash",
        paid_at=datetime.now(),
    )
    fuel = VehicleFuelRecord(
        vehicle_id=car.id,
        amount=500,
        status="approved",
        fuel_time=datetime(2026, 12, 1),
    )
    db.add_all([fuel, payment])
    await db.flush()
    fin = VehicleFinanceService(db)
    data = {
        "vehicle_id": str(car.id),
        "cost_type": "fuel",
        "allocation_date": "2026-12-01",
    }
    for amount in [300, 200]:
        await fin.create_cost_allocation(
            dict(data, source_type="fuel", source_id=str(fuel.id), amount=amount)
        )
    with pytest.raises(HTTPException):
        await fin.create_cost_allocation(
            dict(data, source_type="fuel", source_id=str(fuel.id), amount=1)
        )
    await fin.create_cost_allocation(dict(data, source_type="manual", amount=100))
    report = VehicleReportRepository(db)
    assert (await report.get_overview(2026, 12))["month_total_cost"] == 600
    assert (await report.get_cost_by_type(2026, 12))[0]["amount"] == 600
    aid, user = uuid.uuid4(), uuid.uuid4()
    await db.execute(
        A.insert().values(
            id=aid,
            expense_id=e.id,
            vehicle_id=car.id,
            amount=1000,
            nature="加油",
            plate="T",
        )
    )
    d = Preview(kind="fuel", allocation_id=aid, target_id=fuel.id, amount="400")
    for bad in ["401", "501"]:
        with pytest.raises(HTTPException):
            await v.balances(db, d.model_copy(update={"amount": bad}))
    pre = await v.balances(db, d)
    cmd = Match(
        **d.model_dump(), request_id=uuid.uuid4(), version=pre["version"], reason="test"
    )
    result = await v.match(db, cmd, user)
    assert result == await v.match(db, cmd, user)
    assert Decimal(result["target_remaining"]) == 100
    with pytest.raises(HTTPException):
        await v.match(db, cmd.model_copy(update={"request_id": uuid.uuid4()}), user)
    with pytest.raises(HTTPException):
        await v.guard(db, "expense", e.id)
    out = await board(
        db,
        SimpleNamespace(
            roles=[
                SimpleNamespace(
                    permissions=[SimpleNamespace(code="system:super_admin")]
                )
            ]
        ),
    )
    assert out["data"]["journal"]
    follow = PayablePayment(
        payment_no="p2",
        source_id=e.id,
        source_type="expense",
        amount=100,
        payment_method="cash",
        paid_at=datetime.now(),
    )
    db.add(follow)
    await db.flush()
    supplement = d.model_copy(update={"amount": "100"})
    second = await v.match(
        db,
        Match(
            **supplement.model_dump(),
            request_id=uuid.uuid4(),
            version=(await v.balances(db, supplement))["version"],
            reason="追加支付",
        ),
        user,
    )
    assert Decimal(second["target_remaining"]) == 0
    await v.void(
        db,
        uuid.UUID(second["id"]),
        Void(request_id=uuid.uuid4(), version=1, reason="test"),
        user,
    )
    undo = Void(request_id=uuid.uuid4(), version=1, reason="test")
    key = uuid.UUID(result["id"])
    assert await v.void(db, key, undo, user) == await v.void(db, key, undo, user)
    await v.guard(db, "expense", e.id)
    assert not payment.is_voided
    schedule = v.split(Decimal("6615.08"), date(2026, 1, 1), date(2026, 12, 31))
    assert sum(i["amount"] for i in schedule) == Decimal("6615.08")
    assert schedule[-1]["amount"] == Decimal("551.33")
    from app.services.payable_service import PayableService

    await PayableService(db).void_payment("expense", e.id, payment.id, "test")
    assert payment.is_voided
    with pytest.raises(HTTPException):
        await v.balances(db, d)


async def test_p4_policy_and_advance(aerial):
    from datetime import date
    from decimal import Decimal

    from fastapi import HTTPException
    from sqlalchemy import func, select

    from app.api.vehicle_links import Match, Preview, Void
    from app.models.aerial import AerialPersonnelExpense
    from app.models.bank_ledger import BankLedgerEntry
    from app.models.company_account import CompanyAccount
    from app.models.vehicle_finance import allocations as A
    from app.services import vehicle_links as v

    svc, base = aerial
    db = svc.db
    user = uuid.uuid4()
    account = CompanyAccount(name="p4", account_type="cash")
    other = AerialVehicle(plate_number="other", vehicle_name="other")
    db.add_all([account, other])
    await db.flush()

    async def posted(amount, vehicle):
        entry = BankLedgerEntry(
            account_id=account.id,
            entry_type="manual",
            entry_date=date.today(),
            direction="expense",
            amount=amount,
        )
        db.add(entry)
        await db.flush()
        aid = uuid.uuid4()
        await db.execute(
            A.insert().values(
                id=aid,
                entry_id=entry.id,
                aerial_id=vehicle,
                amount=amount,
                nature="其他",
                plate="T",
            )
        )
        return aid

    vehicle = uuid.UUID(base["aerial_vehicle_id"])
    total = Decimal("6615.08")
    aid = await posted(total, vehicle)
    data = {
        "aerial_vehicle_id": str(vehicle),
        "cost_date": "2026-12-01",
        "cost_type": "insurance",
        "amount": total,
    }
    key = uuid.UUID((await svc.create_cost(data))["id"])
    d = Preview(
        kind="aerial",
        allocation_id=aid,
        target_id=key,
        amount=str(total),
        start="2026-01-01",
        end="2026-12-31",
    )
    with pytest.raises(HTTPException):
        await v.balances(db, d)
    assert (await svc.get_report_costs())[0]["pending"] == 6615.08
    await svc.review_detail("aerial", key, "approved")
    wrong = await posted(total, other.id)
    with pytest.raises(HTTPException, match="车辆"):
        await v.balances(db, d.model_copy(update={"allocation_id": wrong}))

    async def commit(preview):
        p = await v.balances(db, preview)
        return await v.match(
            db,
            Match(
                **preview.model_dump(),
                version=p["version"],
                reason="test",
                request_id=uuid.uuid4(),
            ),
            user,
        )

    link = await commit(d)
    assert len(link["periods"]) == 12
    assert (await svc.get_report_costs())[0]["total"] == 6615.08
    assert (await svc.get_report_costs("2026-12"))[0]["independent"] == 551.33
    assert (await db.scalar(select(func.count()).select_from(BankLedgerEntry))) == 2
    with pytest.raises(HTTPException):
        await svc.delete_cost(str(key))

    async def undo(link):
        await v.void(
            db,
            uuid.UUID(link["id"]),
            Void(version=1, reason="test", request_id=uuid.uuid4()),
            user,
        )

    await undo(link)
    assert (await svc.get_report_costs("2026-12"))[0]["total"] == 6615.08
    ledger = (await svc.create_ledger(dict(base, receivable_amount=100)))["id"]
    exp = await svc.create_expense(
        {
            "ledger_id": ledger,
            "personnel_id": base["personnel_id"],
            "expense_type": "fuel",
            "amount": 10,
            "expense_date": base["work_date"],
        }
    )
    target = uuid.UUID(exp["id"])
    await svc.review_detail("advance", target, "approved")
    link = await commit(
        Preview(
            kind="advance",
            allocation_id=await posted(10, vehicle),
            target_id=target,
            amount="10",
        )
    )
    assert (
        await db.get(AerialPersonnelExpense, target)
    ).reimbursement_status == "reimbursed"
    assert (await svc.get_ledger(ledger))["estimated_profit"] == 90
    await undo(link)
    assert (
        await db.get(AerialPersonnelExpense, target)
    ).reimbursement_status == "pending_reimbursement"
    assert (await svc.get_ledger(ledger))["estimated_profit"] == 90
