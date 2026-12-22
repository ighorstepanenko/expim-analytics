"""Wildberries Statistics API adapter: realization report rows -> unified format."""

from datetime import date
from typing import Any

from app.domain.money import to_kop
from app.integrations.base import MarketplaceAdapter
from app.integrations.common import FetchResult, NormalizedReturn, NormalizedSale
from app.integrations.registry import register

REPORT_ENDPOINT = "/api/v5/supplier/reportDetailByPeriod"


@register
class WildberriesAdapter(MarketplaceAdapter):
    code = "wb"

    def fetch(self, date_from: date, date_to: date) -> FetchResult:
        report = self.client.get(REPORT_ENDPOINT, {"dateFrom": date_from.isoformat(), "dateTo": date_to.isoformat()})
        result = FetchResult(sales=[], returns=[])
        for row in report["rows"]:
            if row["doc_type_name"] == "Продажа":
                result.sales.append(self._sale(row))
            elif row["doc_type_name"] == "Возврат":
                result.returns.append(self._return(row))
        return result

    @staticmethod
    def _sale(row: dict[str, Any]) -> NormalizedSale:
        return NormalizedSale(
            external_id=row["srid"],
            external_sku=str(row["nm_id"]),
            date=row["sale_dt"][:10],
            quantity=int(row["quantity"]),
            unit_price_kop=to_kop(row["retail_price_withdisc_rub"]),
            raw=row,
        )

    @staticmethod
    def _return(row: dict[str, Any]) -> NormalizedReturn:
        return NormalizedReturn(
            external_id=str(row["rrd_id"]),
            sale_external_id=row["srid"],
            date=row["sale_dt"][:10],
            quantity=int(row["quantity"]),
            disposition="write_off" if row.get("return_kind") == "defect" else "restock",
            reason=row.get("return_reason"),
            logistics_kop=to_kop(row.get("delivery_rub", 0)),
            raw=row,
        )
