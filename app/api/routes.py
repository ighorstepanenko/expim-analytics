"""HTTP endpoints. Thin: parse the request, call a service, return its result."""

from typing import Any

from fastapi import APIRouter, Request

from app.api.deps import Conn, Today
from app.api.schemas import PurchaseIn, SaleIn
from app.config import MOCK_API_DIR
from app.domain.errors import NotFoundError
from app.integrations.clients import mock_clients
from app.services import meta, operations, reports, seed, sync

JSON = dict[str, Any]
FROM, TO = reports.ALL_TIME

router = APIRouter(prefix="/api")


@router.get("/meta")
def get_meta(conn: Conn, today: Today) -> JSON:
    return meta.app_meta(conn, today)


@router.get("/dashboard")
def dashboard(
    conn: Conn,
    today: Today,
    date_from: str = FROM,
    date_to: str = TO,
    compare_from: str | None = None,
    compare_to: str | None = None,
    compare: bool = True,
) -> JSON:
    return reports.dashboard(conn, date_from, date_to, today, compare_from, compare_to, compare)


@router.get("/returns-report")
def returns_report(conn: Conn, date_from: str = FROM, date_to: str = TO) -> JSON:
    return reports.returns_report(conn, date_from, date_to)


@router.get("/stock")
def stock(conn: Conn, today: Today, date_to: str = TO) -> JSON:
    return reports.stock(conn, date_to, today)


@router.get("/purchases")
def purchases(conn: Conn, date_from: str = FROM, date_to: str = TO, product_id: int | None = None) -> list[JSON]:
    return reports.purchases_list(conn, date_from, date_to, product_id)


@router.get("/sales")
def sales(
    conn: Conn,
    date_from: str = FROM,
    date_to: str = TO,
    product_id: int | None = None,
    marketplace: str | None = None,
) -> list[JSON]:
    return reports.sales_list(conn, date_from, date_to, product_id, marketplace)


@router.get("/sales/{sale_id}")
def sale_detail(conn: Conn, sale_id: int) -> JSON:
    detail = reports.sale_detail(conn, sale_id)
    if detail is None:
        raise NotFoundError("Продажа не найдена")
    return detail


@router.get("/breakdown/{metric}")
def breakdown(
    conn: Conn,
    metric: str,
    date_from: str = FROM,
    date_to: str = TO,
    product_id: int | None = None,
    marketplace: str | None = None,
    expense_type: str | None = None,
) -> JSON:
    return reports.breakdown(conn, metric, date_from, date_to, product_id, marketplace, expense_type)


@router.post("/purchases", status_code=201)
def add_purchase(conn: Conn, today: Today, data: PurchaseIn) -> JSON:
    purchase_id = operations.add_purchase(
        conn,
        product_id=data.product_id,
        purchase_date=data.purchase_date,
        quantity=data.quantity,
        unit_cost=data.unit_cost,
        today=today,
    )
    return {"id": purchase_id}


@router.post("/sales", status_code=201)
def add_sale(conn: Conn, today: Today, data: SaleIn) -> JSON:
    sale_id = operations.add_sale(
        conn,
        marketplace=data.marketplace,
        product_id=data.product_id,
        sale_date=data.sale_date,
        quantity=data.quantity,
        unit_price=data.unit_price,
        expenses={"commission": data.commission, "logistics": data.logistics, "ads": data.ads},
        today=today,
    )
    return {"id": sale_id}


@router.post("/sync")
def run_sync(conn: Conn, today: Today) -> JSON:
    return {"results": sync.run_sync(conn, mock_clients(MOCK_API_DIR), today)}


@router.post("/reset")
def reset(request: Request) -> JSON:
    seed.init_database(request.app.state.db_path, reset=True)
    return {"status": "ok"}
