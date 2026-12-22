"""Unified (marketplace-agnostic) format that every adapter produces."""

import hashlib
import json
from dataclasses import dataclass, field
from typing import Any


def _hash(data: dict[str, Any]) -> str:
    return hashlib.sha256(json.dumps(data, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def sale_hash(product_id: int, date: str, quantity: int, unit_price_kop: int) -> str:
    return _hash({"product_id": product_id, "date": date, "quantity": quantity, "unit_price_kop": unit_price_kop})


def return_hash(sale_id: int, date: str, quantity: int, disposition: str, logistics_kop: int) -> str:
    return _hash(
        {
            "sale_id": sale_id,
            "date": date,
            "quantity": quantity,
            "disposition": disposition,
            "logistics_kop": logistics_kop,
        }
    )


@dataclass
class NormalizedSale:
    external_id: str
    external_sku: str
    date: str
    quantity: int
    unit_price_kop: int
    raw: dict[str, Any] = field(repr=False)


@dataclass
class NormalizedReturn:
    external_id: str
    sale_external_id: str
    date: str
    quantity: int
    disposition: str  # restock | write_off
    reason: str | None
    logistics_kop: int
    raw: dict[str, Any] = field(repr=False)


@dataclass
class FetchResult:
    sales: list[NormalizedSale]
    returns: list[NormalizedReturn]
