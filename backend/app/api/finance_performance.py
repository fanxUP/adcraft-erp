from datetime import date
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from fastapi.responses import Response

from app.core.database import get_db
from app.core.permissions import require_permission
from app.schemas.common import success
from app.services.finance_performance import FinancePerformanceService

router = APIRouter(prefix="/finance", tags=["Finance performance"])
read_finance_costs = require_permission("finance:view_cost")


@router.get("/vehicle-performance")
async def vehicle_performance(
    start_date: date | None = Query(None),
    end_date: date | None = Query(None),
    object_type: Literal["all", "vehicle", "aerial"] = "all",
    db=Depends(get_db),
    _user=Depends(read_finance_costs),
):
    try:
        return success(
            await FinancePerformanceService(db).list_performance(
                start_date=start_date, end_date=end_date, object_type=object_type
            )
        )
    except ValueError as exc:
        return {"code": 40001, "message": str(exc), "data": None}


@router.get("/vehicle-performance/details")
async def vehicle_performance_details(
    object_type: Literal["vehicle", "aerial"],
    object_id: UUID,
    start_date: date | None = Query(None),
    end_date: date | None = Query(None),
    db=Depends(get_db),
    _user=Depends(read_finance_costs),
):
    try:
        return success(
            await FinancePerformanceService(db).details(
                object_type=object_type,
                object_id=object_id,
                start_date=start_date,
                end_date=end_date,
            )
        )
    except ValueError as exc:
        return {"code": 40401, "message": str(exc), "data": None}


@router.get("/personnel-activity")
async def personnel_activity(
    start_date: date | None = Query(None),
    end_date: date | None = Query(None),
    employee_id: UUID | None = Query(None),
    db=Depends(get_db),
    _user=Depends(require_permission("salary:read")),
):
    try:
        return success(
            await FinancePerformanceService(db).personnel_activity(
                start_date=start_date, end_date=end_date, employee_id=employee_id
            )
        )
    except ValueError as exc:
        return {"code": 40001, "message": str(exc), "data": None}


@router.get("/vehicle-performance/export")
async def export_vehicle_performance(
    start_date: date | None = Query(None),
    end_date: date | None = Query(None),
    object_type: Literal["all", "vehicle", "aerial"] = "all",
    db=Depends(get_db),
    _user=Depends(read_finance_costs),
):
    try:
        content = await FinancePerformanceService(db).export_csv(
            start_date=start_date, end_date=end_date, object_type=object_type
        )
    except ValueError as exc:
        return {"code": 40001, "message": str(exc), "data": None}
    return Response(
        content=content,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": "attachment; filename=vehicle-performance.csv"},
    )


@router.get("/personnel-activity/export")
async def export_personnel_activity(
    start_date: date | None = Query(None),
    end_date: date | None = Query(None),
    employee_id: UUID | None = Query(None),
    db=Depends(get_db),
    _user=Depends(require_permission("salary:read")),
):
    try:
        content = await FinancePerformanceService(db).export_personnel_csv(
            start_date=start_date, end_date=end_date, employee_id=employee_id
        )
    except ValueError as exc:
        return {"code": 40001, "message": str(exc), "data": None}
    return Response(
        content=content,
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": "attachment; filename=personnel-activity.csv"},
    )
