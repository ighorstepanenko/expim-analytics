"""Wildberries adapter. Reads a mock realization report instead of calling the Statistics API."""

import json
from pathlib import Path

from app.integrations.common import FetchResult, NormalizedReturn, NormalizedSale

MARKETPLACE = "wb"


def _to_kop(value) -> int:
    return int(round(float(value) * 100))


def fetch(mock_dir: Path) -> FetchResult:
    report = json.loads((mock_dir / "wb_report_detail.json").read_text(encoding="utf-8"))

    sales, returns = [], []
    for row in report["rows"]:
        if row["doc_type_name"] == "Продажа":
            sales.append(
                NormalizedSale(
                    external_id=row["srid"],
                    external_sku=str(row["nm_id"]),
                    date=row["sale_dt"][:10],
                    quantity=int(row["quantity"]),
                    unit_price_kop=_to_kop(row["retail_price_withdisc_rub"]),
                    raw=row,
                )
            )
        elif row["doc_type_name"] == "Возврат":
            returns.append(
                NormalizedReturn(
                    external_id=str(row["rrd_id"]),
                    sale_external_id=row["srid"],
                    date=row["sale_dt"][:10],
                    quantity=int(row["quantity"]),
                    disposition="write_off" if row.get("return_kind") == "defect" else "restock",
                    reason=row.get("return_reason"),
                    logistics_kop=_to_kop(row.get("delivery_rub", 0)),
                    raw=row,
                )
            )
    return FetchResult(sales, returns)
