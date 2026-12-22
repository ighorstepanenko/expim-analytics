"""Ozon Seller API adapter: FBO postings and returns -> unified format."""

from datetime import date
from typing import Any

from app.domain.money import to_kop
from app.integrations.base import MarketplaceAdapter
from app.integrations.common import FetchResult, NormalizedReturn, NormalizedSale
from app.integrations.registry import register

POSTINGS_ENDPOINT = "/v3/posting/fbo/list"
RETURNS_ENDPOINT = "/v1/returns/list"
_WRITE_OFF_STATUSES = {"Utilized", "Defect", "UtilizingByDefect"}


@register
class OzonAdapter(MarketplaceAdapter):
    code = "ozon"

    def fetch(self, date_from: date, date_to: date) -> FetchResult:
        window = {"since": f"{date_from.isoformat()}T00:00:00Z", "to": f"{date_to.isoformat()}T23:59:59Z"}
        postings = self.client.get(POSTINGS_ENDPOINT, {"filter": window})
        returns = self.client.get(RETURNS_ENDPOINT, {"filter": {"logistic_return_date": window}})
        return FetchResult(
            sales=[sale for posting in postings["result"] for sale in self._sales(posting)],
            returns=[self._return(r) for r in returns["returns"]],
        )

    @staticmethod
    def _sales(posting: dict[str, Any]) -> list[NormalizedSale]:
        # One posting may contain several products: one sale row per product.
        return [
            NormalizedSale(
                external_id=f"{posting['posting_number']}:{item['offer_id']}",
                external_sku=item["offer_id"],
                date=posting["in_process_at"][:10],
                quantity=int(item["quantity"]),
                unit_price_kop=to_kop(item["price"]),
                raw={"posting": posting["posting_number"], **item},
            )
            for item in posting["products"]
        ]

    @staticmethod
    def _return(r: dict[str, Any]) -> NormalizedReturn:
        return NormalizedReturn(
            external_id=str(r["id"]),
            sale_external_id=f"{r['posting_number']}:{r['product']['offer_id']}",
            date=r["logistic"]["return_date"][:10],
            quantity=int(r["product"]["quantity"]),
            disposition="write_off" if r["visual"]["status"]["sys_name"] in _WRITE_OFF_STATUSES else "restock",
            reason=r.get("return_reason_name"),
            logistics_kop=to_kop(r.get("logistic_return_amount", 0)),
            raw=r,
        )
