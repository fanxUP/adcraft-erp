from datetime import date
from typing import Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class Allocation(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True, extra="forbid")
    vehicle_type: Literal["aerial", "ordinary"]
    vehicle_id: UUID
    nature: Literal[
        "加油",
        "维修",
        "保养",
        "轮胎",
        "配件",
        "退款",
        "服务收入",
        "工资",
        "提成",
        "报销",
        "外聘劳务",
        "过路",
        "保险",
        "赔款",
        "退费",
        "其他",
    ]
    month: str | None = Field(None, pattern=r"^[0-9]{4}-(0[1-9]|1[0-2])$")
    reason: str | None = Field(None, max_length=255)
    insurance: str | None = Field(None, max_length=80)
    policy_start: date | None = None
    policy_end: date | None = None
    refund_of: UUID | None = None


class Person(BaseModel):
    kind: Literal["employee", "external", "driver"]
    person_id: UUID
    role: Literal["经办人", "收款人", "成本承担人"]


class FinanceLinks(BaseModel):
    vehicle_allocations: list[Allocation] | None = Field(None, max_length=1)
    personnel_links: list[Person] | None = Field(None, max_length=12)
    pending_reason: str | None = Field(None, max_length=255)
