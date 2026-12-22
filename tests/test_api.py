"""End-to-end tests: assignment data -> SQL reports -> API, including sync of returns."""

from datetime import date

import pytest
from fastapi.testclient import TestClient

from app.api.deps import get_today
from app.main import create_app

PERIOD = {"date_from": "2026-12-01", "date_to": "2026-12-31"}


TODAY = date(2026, 12, 22)


@pytest.fixture
def client(tmp_path):
    app = create_app(tmp_path / "test.db")
    app.dependency_overrides[get_today] = lambda: TODAY
    return TestClient(app)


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
    r = client.post(
        "/api/purchases", json={"product_id": 1, "purchase_date": "2026-12-31", "quantity": 6, "unit_cost": 500}
    )
    assert r.status_code == 422
    assert "будущем" in r.text


def test_breakdown_lines_sum_up_to_metric(client):
    t = totals(client)
    for metric, key in [("revenue", "net_revenue"), ("cogs", "cogs"), ("expenses", "expenses"), ("profit", "profit")]:
        assert client.get(f"/api/breakdown/{metric}", params=PERIOD).json()["total"] == t[key]


def test_new_purchase_and_sale_trigger_recalculation(client):
    product_b = next(p["id"] for p in client.get("/api/meta").json()["products"] if p["name"] == "Товар Б")

    r = client.post(
        "/api/sales",
        json={
            "marketplace": "wb",
            "product_id": product_b,
            "sale_date": "2026-12-10",
            "quantity": 3,
            "unit_price": 1300,
            "commission": 200,
            "logistics": 60,
            "ads": 0,
        },
    )
    assert r.status_code == 201
    t = totals(client)
    assert t["net_revenue"] == 6900 + 3900
    assert t["cogs"] == 4000 + 3 * 600
    assert t["profit"] == 1610 + 3900 - 1800 - 260

    # Товар Б is sold out now: another sale must be rejected and change nothing
    r = client.post(
        "/api/sales",
        json={
            "marketplace": "ozon",
            "product_id": product_b,
            "sale_date": "2026-12-11",
            "quantity": 1,
            "unit_price": 1200,
        },
    )
    assert r.status_code == 422
    assert totals(client)["profit"] == 1610 + 3900 - 1800 - 260

    r = client.post(
        "/api/purchases",
        json={
            "product_id": product_b,
            "purchase_date": "2026-12-11",
            "quantity": 10,
            "unit_cost": 550,
        },
    )
    assert r.status_code == 201
    assert totals(client)["stock_value"] == 1000 + 10 * 550


def test_sync_imports_returns_idempotently(client):
    first = client.post("/api/sync").json()["results"]
    assert all(r["status"] == "success" for r in first)
    assert sum(r["inserted"] for r in first) == 2  # two returns
    assert sum(r["unchanged"] for r in first) == 3  # sales already known from seed

    t = totals(client)
    assert (t["net_revenue"], t["cogs"], t["expenses"], t["write_offs"], t["profit"]) == (4200, 2400, 1420, 1000, -620)
    assert t["stock_value"] == 3400

    second = client.post("/api/sync").json()["results"]
    assert sum(r["inserted"] + r["updated"] for r in second) == 0
    assert totals(client) == t

    returns = client.get("/api/returns-report", params=PERIOD).json()["summary"]
    assert returns["returned_qty"] == 2
    assert returns["losses"] == {"return_logistics": 130, "write_offs": 1000, "sunk_sale_expenses": 520, "total": 1650}


def test_purchase_lots_show_what_happened_to_each_unit(client):
    client.post("/api/sync")
    lots = {(p["product"], p["purchase_date"]): p for p in client.get("/api/purchases", params=PERIOD).json()}

    b = lots[("Товар Б", "2026-12-04")]  # 5 bought, 2 sold, 1 came back to stock
    assert (b["sold_qty"], b["restocked_qty"], b["written_off_qty"], b["remaining_qty"]) == (1, 1, 0, 4)
    a2 = lots[("Товар А", "2026-12-03")]  # 3 bought, 2 sold, 1 of them returned as defect
    assert (a2["sold_qty"], a2["written_off_qty"], a2["remaining_qty"], a2["remaining"]) == (1, 1, 1, 1000)
    for lot in lots.values():
        assert lot["sold_qty"] + lot["written_off_qty"] + lot["remaining_qty"] == lot["quantity"]


def test_dashboard_compares_with_previous_period(client):
    data = client.get("/api/dashboard", params={"date_from": "2026-12-06", "date_to": "2026-12-07"}).json()
    prev = data["previous"]
    assert (prev["date_from"], prev["date_to"]) == ("2026-12-04", "2026-12-05")
    assert prev["totals"]["net_revenue"] == 3000  # Ozon sale of 05.12
    assert data["totals"]["net_revenue"] == 1500 + 2400

    custom = client.get(
        "/api/dashboard", params={**PERIOD, "compare_from": "2026-11-01", "compare_to": "2026-11-30"}
    ).json()
    assert custom["previous"]["totals"]["has_data"] is False

    assert client.get("/api/dashboard", params={**PERIOD, "compare": 0}).json()["previous"] is None


def test_meta_reports_last_sync_per_marketplace(client):
    before = {s["code"]: s["last_success_at"] for s in client.get("/api/meta").json()["sync"]}
    assert before == {"ozon": None, "wb": None}
    client.post("/api/sync")
    after = client.get("/api/meta").json()["sync"]
    assert all(s["last_success_at"] and s["last_status"] == "success" for s in after)
