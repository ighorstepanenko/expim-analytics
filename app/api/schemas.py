"""Request bodies. Only shape and simple ranges here; business rules live in services."""

from datetime import date
from typing import Literal

from pydantic import BaseModel, Field


class PurchaseIn(BaseModel):
    product_id: int
    purchase_date: date
    quantity: int = Field(gt=0)
    unit_cost: float = Field(ge=0)


class SaleIn(BaseModel):
    marketplace: Literal["ozon", "wb"]
    product_id: int
    sale_date: date
    quantity: int = Field(gt=0)
    unit_price: float = Field(ge=0)
    commission: float = Field(default=0, ge=0)
    logistics: float = Field(default=0, ge=0)
    ads: float = Field(default=0, ge=0)
