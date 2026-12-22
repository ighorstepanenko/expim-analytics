"""Marketplace adapters: contract, registry and plugging in a new marketplace without changing the core."""

from datetime import date

import pytest
from fastapi.testclient import TestClient

from app.api.deps import get_today
from app.config import MOCK_API_DIR
from app.db.connection import connect
from app.db.repositories import facts
from app.integrations import registry
from app.integrations.base import MarketplaceAdapter
from app.integrations.clients import MockClient
from app.integrations.common import FetchResult, NormalizedSale
from app.main import create_app

TODAY = date(2026, 12, 22)
WINDOW = (date(2026, 11, 22), TODAY)


def test_built_in_adapters_are_registered():
    assert set(registry.ADAPTERS) >= {"ozon", "wb"}


@pytest.mark.parametrize(("code", "sales", "returns"), [("ozon", 2, 1), ("wb", 1, 1)])
def test_adapter_turns_marketplace_response_into_unified_format(code, sales, returns):
    result = registry.ADAPTERS[code](MockClient(MOCK_API_DIR, code)).fetch(*WINDOW)

    assert (len(result.sales), len(result.returns)) == (sales, returns)
    assert all(s.quantity > 0 and s.unit_price_kop > 0 for s in result.sales)
    assert all(r.disposition in ("restock", "write_off") for r in result.returns)


def test_adapter_without_fetch_cannot_be_created():
    class Incomplete(MarketplaceAdapter):
        code = "incomplete"

    with pytest.raises(TypeError):
        Incomplete(MockClient(MOCK_API_DIR, "incomplete"))  # type: ignore[abstract]


def test_duplicate_registration_is_rejected():
    with pytest.raises(ValueError, match="already registered"):
        registry.register(registry.ADAPTERS["ozon"])


def test_new_marketplace_plugs_in_without_changing_sync_or_reports(tmp_path, monkeypatch):
    """Yandex Market: one adapter class + a reference data row. Sync, FIFO and reports are not touched."""
    monkeypatch.setattr(registry, "ADAPTERS", dict(registry.ADAPTERS))  # isolate the global registry

    @registry.register
    class YandexMarketAdapter(MarketplaceAdapter):
        code = "ym"

        def fetch(self, date_from: date, date_to: date) -> FetchResult:
            sale = NormalizedSale("YM-1", "YM-B", "2026-12-08", 1, 1300_00, raw={"orderId": "YM-1"})
            return FetchResult(sales=[sale], returns=[])

    db_path = tmp_path / "test.db"
    app = create_app(db_path)
    app.dependency_overrides[get_today] = lambda: TODAY
    client = TestClient(app)

    conn = connect(db_path)
    with conn:
        product_b = next(p["id"] for p in facts.list_products(conn) if p["name"] == "Товар Б")
        ym_id = facts.insert_marketplace(conn, "ym", "Яндекс Маркет")
        facts.insert_listing(conn, product_b, ym_id, "YM-B")
    conn.close()

    results = {r["marketplace"]: r for r in client.post("/api/sync").json()["results"]}
    assert results["ym"]["inserted"] == 1 and results["ym"]["status"] == "success"

    params = {"date_from": "2026-12-01", "date_to": "2026-12-31"}
    by_mp = {m["marketplace"]: m for m in client.get("/api/dashboard", params=params).json()["by_marketplace"]}
    assert by_mp["ym"]["net_revenue"] == 1300
    assert by_mp["ym"]["cogs"] == 600  # next FIFO unit of Товар Б


def test_registered_adapter_without_reference_row_is_reported_not_crashing(tmp_path, monkeypatch):
    monkeypatch.setattr(registry, "ADAPTERS", dict(registry.ADAPTERS))

    @registry.register
    class GhostAdapter(MarketplaceAdapter):
        code = "ghost"

        def fetch(self, date_from: date, date_to: date) -> FetchResult:
            raise AssertionError("must not be called for an unknown marketplace")

    app = create_app(tmp_path / "test.db")
    app.dependency_overrides[get_today] = lambda: TODAY
    results = {r["marketplace"]: r for r in TestClient(app).post("/api/sync").json()["results"]}

    assert results["ghost"]["status"] == "failed"
    assert results["ozon"]["status"] == "success"
