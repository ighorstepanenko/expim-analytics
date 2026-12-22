"""Ozon adapter. Reads mock responses instead of calling the Seller API."""

import json
from pathlib import Path

from app.integrations.common import FetchResult, NormalizedReturn, NormalizedSale

MARKETPLACE = "ozon"
_WRITE_OFF_STATUSES = {"Utilized", "Defect", "UtilizingByDefect"}


def _to_kop(value) -> int:
    return int(round(float(value) * 100))


def fetch(mock_dir: Path) -> FetchResult:
    postings = json.loads((mock_dir / "ozon_postings.json").read_text(encoding="utf-8"))
    returns = json.loads((mock_dir / "ozon_returns.json").read_text(encoding="utf-8"))

    sales = []
    for posting in postings["result"]:
        # One posting may contain several products: one sale row per product.
        for item in posting["products"]:
            sales.append(
                NormalizedSale(
                    external_id=f"{posting['posting_number']}:{item['offer_id']}",
                    external_sku=item["offer_id"],
                    date=posting["in_process_at"][:10],
                    quantity=int(item["quantity"]),
                    unit_price_kop=_to_kop(item["price"]),
                    raw={"posting": posting["posting_number"], **item},
                )
            )

    norm_returns = [
        NormalizedReturn(
            external_id=str(r["id"]),
            sale_external_id=f"{r['posting_number']}:{r['product']['offer_id']}",
            date=r["logistic"]["return_date"][:10],
            quantity=int(r["product"]["quantity"]),
            disposition="write_off" if r["visual"]["status"]["sys_name"] in _WRITE_OFF_STATUSES else "restock",
            reason=r.get("return_reason_name"),
            logistics_kop=_to_kop(r.get("logistic_return_amount", 0)),
            raw=r,
        )
        for r in returns["returns"]
    ]
    return FetchResult(sales, norm_returns)
