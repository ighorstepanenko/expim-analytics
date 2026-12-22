from datetime import date
from typing import Literal

from pydantic import BaseModel, Field, field_validator

from app import clock


def _not_in_future(value: date) -> date:
    if value > clock.today():
        raise ValueError("дата операции не может быть в будущем")
    return value


class PurchaseIn(BaseModel):
    product_id: int
    purchase_date: date
    quantity: int = Field(gt=0)
    unit_cost: float = Field(ge=0)

    _check_date = field_validator("purchase_date")(_not_in_future)


class SaleIn(BaseModel):
    marketplace: Literal["ozon", "wb"]
    product_id: int
    sale_date: date
    quantity: int = Field(gt=0)
    unit_price: float = Field(ge=0)
    commission: float = Field(default=0, ge=0)
    logistics: float = Field(default=0, ge=0)
    ads: float = Field(default=0, ge=0)

    _check_date = field_validator("sale_date")(_not_in_future)
