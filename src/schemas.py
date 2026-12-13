"""Teaching schema for retail intent extraction."""

from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator
from pydantic_core import PydanticCustomError


class RetailIntent(BaseModel):
    model_config = ConfigDict(strict=True, extra="forbid")

    operation: Literal["query_order", "return_items", "exchange_items", "unknown"]
    order_id: str | None
    quantity: Annotated[int, Field(ge=1)] | None
    preserve_gifts: bool | None

    @field_validator("order_id")
    @classmethod
    def reject_blank_order_id(cls, value):
        """Reject empty or whitespace-only IDs; preserve all other text verbatim."""
        if value is not None and not value.strip():
            raise PydanticCustomError("blank_order_id", "Order ID must contain non-whitespace text")
        return value
