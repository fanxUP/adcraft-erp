"""Competing transactions against one payment in a disposable schema."""

import asyncio
import os
from datetime import date
from decimal import Decimal
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi import HTTPException
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

import app.main  # noqa: F401
from app.api.vehicle_links import Match, Preview, check
from app.models.base import Base
from app.models.payment import Expense
from app.models.vehicle import Vehicle, VehicleCertificate
from app.models.vehicle_finance import allocations
from app.repositories.vehicle_report_repo import VehicleReportRepository
from app.services import vehicle_links as service


def test_read_does_not_grant_match():
    user = SimpleNamespace(
        roles=[
            SimpleNamespace(
                permissions=[
                    SimpleNamespace(code=k)
                    for k in ("resource_center:read", "vehicle:read")
                ]
            )
        ]
    )
    check(user, "fuel")
    for kind in ("fuel", "aerial"):
        with pytest.raises(HTTPException) as err:
            check(user, kind, True)
        assert err.value.status_code == 403


@pytest.mark.asyncio
async def test_parallel_policy_matches():
    url = os.getenv("EXPENDITURE_TEST_URL")
    if not url:
        if os.getenv("CI_REQUIRE_DATABASE_TESTS") == "1":
            pytest.fail("missing test URL")
        pytest.skip("requires isolated PostgreSQL")
    engine = create_async_engine(url)
    schema = "p4_" + uuid4().hex
    path = text(f"SET LOCAL search_path TO {schema}")
    aid = uuid4()
    amount = Decimal("6615.08")
    try:
        async with engine.begin() as conn:
            await conn.execute(text(f"CREATE SCHEMA {schema}"))
            await conn.execute(path)
            await conn.run_sync(Base.metadata.create_all)
        async with AsyncSession(engine) as db, db.begin():
            await db.execute(path)
            car = Vehicle(vehicle_type="van", plate_number="T", vehicle_name="T")
            source = Expense(expense_no="p4", amount=amount, payable_amount=0)
            db.add_all([car, source])
            await db.flush()
            policies = [
                VehicleCertificate(
                    vehicle_id=car.id,
                    certificate_type="commercial_insurance",
                    amount=amount,
                )
                for _ in range(2)
            ]
            db.add_all(policies)
            await db.flush()
            await db.execute(
                allocations.insert().values(
                    id=aid,
                    expense_id=source.id,
                    vehicle_id=car.id,
                    plate="T",
                    amount=amount,
                    nature="保险",
                )
            )
            commands = []
            for policy in policies:
                data = Preview(
                    kind="certificate",
                    target_id=policy.id,
                    allocation_id=aid,
                    amount=str(amount),
                    start=date(2025, 1, 1),
                    end=date(2025, 12, 31),
                )
                pre = await service.balances(db, data)
                commands.append(
                    Match(
                        **data.model_dump(),
                        version=pre["version"],
                        request_id=uuid4(),
                        reason="核对凭证",
                    )
                )
        barrier = asyncio.Barrier(2)

        async def attempt(cmd):
            try:
                async with AsyncSession(engine) as db, db.begin():
                    await db.execute(path)
                    await barrier.wait()
                    await service.match(db, cmd, uuid4())
                return 200
            except HTTPException as exc:
                return exc.status_code

        async with asyncio.timeout(20):
            assert sorted(
                await asyncio.gather(*(attempt(cmd) for cmd in commands))
            ) == [200, 409]
        async with AsyncSession(engine) as db, db.begin():
            await db.execute(path)
            assert await db.scalar(select(func.sum(service.periods.c.amount))) == amount
            report = VehicleReportRepository(db)
            assert (await report.get_overview(2025, 12))[
                "month_insurance_cost"
            ] == 551.33
    finally:
        async with engine.begin() as conn:
            await conn.execute(text(f"DROP SCHEMA IF EXISTS {schema} CASCADE"))
        await engine.dispose()
