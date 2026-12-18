from typing import Annotated, Literal

from pydantic import BaseModel, StringConstraints


class FinanceCategoryRename(BaseModel):
    vehicle_scope: Literal["none","both","aerial"] | None = None
    vehicle_required: bool | None = None
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=64)]
