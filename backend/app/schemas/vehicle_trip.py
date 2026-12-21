from datetime import UTC, datetime
from uuid import UUID

from pydantic import BaseModel, Field, field_validator


class TripCheck(BaseModel):
    expected_vehicle_id: UUID | None = None
    expected_driver_id: UUID | None = None
    checked: bool | None = None

    @field_validator("start_time", "return_time", mode="before", check_fields=False)
    @classmethod
    def empty_time(cls, value):
        return None if value == "" else value

    @field_validator("start_time", "return_time", check_fields=False)
    @classmethod
    def utc_time(cls, value):
        if value and value.tzinfo:
            return value.astimezone(UTC).replace(tzinfo=None)
        return value


class DispatchStart(TripCheck):
    start_time: datetime | None = None
    start_mileage: float | None = Field(None, ge=0, allow_inf_nan=False)
    start_photo_url: str | None = None
    start_remark: str | None = None


class DispatchArrive(BaseModel):
    arrive_remark: str | None = None


class DispatchReturn(TripCheck):
    return_time: datetime | None = None
    end_mileage: float | None = Field(None, ge=0, allow_inf_nan=False)
    return_photo_url: str | None = None
    return_remark: str | None = None
    abnormal_flag: bool = False
    abnormal_description: str | None = None
