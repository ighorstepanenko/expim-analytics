"""End-to-end tests: assignment data -> SQL reports -> API, including sync of returns."""

from datetime import date

import pytest
from fastapi.testclient import TestClient

from app import clock
from app.main import create_app

PERIOD = {"date_from": "2026-12-01", "date_to": "2026-12-31"}


TODAY = date(2026, 12, 22)


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(clock, "today", lambda: TODAY)
    return TestClient(create_app(tmp_path / "test.db"))


def totals(client) -> dict:
    return client.get("/api/dashboard", params=PERIOD).json()["totals"]


def test_pnl_matches_assignment_data(client):
    data = client.get("/api/dashboard", params=PERIOD).json()
    t = data["totals"]

    assert (t["net_revenue"], t["cogs"], t["expenses"], t["profit"]) == (6900, 4000, 1290, 1610)
    assert t["margin"] == 23.3
    assert (t["stock_qty"], t["stock_value"]) == (4, 2800)

    by_product = {p["product"]: (p["net_revenue"], p["cogs"], p["expenses"], p["profit"]) for p in data["by_product"]}
    assert by_product == {"Товар А": (4500, 2800, 850, 850), "Товар Б": (2400, 1200, 440, 760)}

    by_mp = {m["marketplace"]: m["profit"] for m in data["by_marketplace"]}
    assert by_mp == {"ozon": 1410, "wb": 200}


def test_stock_is_shown_as_of_today_when_period_ends_in_future(client):
    future = client.get("/api/stock", params={"date_to": "2026-12-31"}).json()
    assert (future["as_of"], future["is_today"]) == ("2026-12-22", True)

    past = client.get("/api/stock", params={"date_to": "2026-12-05"}).json()  # before sales of 06.12 and 07.12
    assert (past["as_of"], past["is_today"]) == ("2026-12-05", False)
    assert (past["quantity"], past["value"]) == (7, 1000 * 2 + 600 * 5)


def test_operations_in_the_future_are_rejected(client):
    r = client.post("/api/purchases", json={"product_id": 1, "purchase_date": "2026-12-31", "quantity": 6, "unit_cost": 500})
    assert r.status_code == 422
    assert "будущем" in r.text


def test_breakdown_lines_sum_up_to_metric(client):
    t = totals(client)
    for metric, key in [("revenue", "net_revenue"), ("cogs", "cogs"), ("expenses", "expenses"), ("profit", "profit")]:
        assert client.get(f"/api/breakdown/{metric}", params=PERIOD).json()["total"] == t[key]


def test_new_purchase_and_sale_trigger_recalculation(client):
    product_b = next(p["id"] for p in client.get("/api/meta").json()["products"] if p["name"] == "Товар Б")

    r = client.post("/api/sales", json={
        "marketplace": "wb", "product_id": product_b, "sale_date": "2026-12-10",
        "quantity": 3, "unit_price": 1300, "commission": 200, "logistics": 60, "ads": 0,
    })
    assert r.status_code == 201
    t = totals(client)
    assert t["net_revenue"] == 6900 + 3900
    assert t["cogs"] == 4000 + 3 * 600
    assert t["profit"] == 1610 + 3900 - 1800 - 260

    # Товар Б is sold out now: another sale must be rejected and change nothing
    r = client.post("/api/sales", json={
        "marketplace": "ozon", "product_id": product_b, "sale_date": "2026-12-11", "quantity": 1, "unit_price": 1200,
    })
    assert r.status_code == 422
    assert totals(client)["profit"] == 1610 + 3900 - 1800 - 260

    r = client.post("/api/purchases", json={
        "product_id": product_b, "purchase_date": "2026-12-11", "quantity": 10, "unit_cost": 550,
    })
    assert r.status_code == 201
    assert totals(client)["stock_value"] == 1000 + 10 * 550


def test_sync_imports_returns_idempotently(client):
    first = client.post("/api/sync").json()["results"]
    assert all(r["status"] == "success" for r in first)
    assert sum(r["inserted"] for r in first) == 2       # two returns
    assert sum(r["unchanged"] for r in first) == 3      # sales already known from seed

    t = totals(client)
    assert (t["net_revenue"], t["cogs"], t["expenses"], t["write_offs"], t["profit"]) == (4200, 2400, 1420, 1000, -620)
    assert t["stock_value"] == 3400

    second = client.post("/api/sync").json()["results"]
    assert sum(r["inserted"] + r["updated"] for r in second) == 0
    assert totals(client) == t

    returns = client.get("/api/returns-report", params=PERIOD).json()["summary"]
    assert returns["returned_qty"] == 2
    assert returns["losses"] == {"return_logistics": 130, "write_offs": 1000, "sunk_sale_expenses": 520, "total": 1650}
