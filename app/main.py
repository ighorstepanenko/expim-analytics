import os
import sqlite3
from collections.abc import Iterator
from pathlib import Path
from typing import Annotated, Any

from fastapi import APIRouter, Depends, FastAPI, HTTPException, Request
from fastapi.staticfiles import StaticFiles

from app import clock, db, operations, reports
from app.fifo import LedgerError
from app.integrations.sync import run_sync
from app.models import PurchaseIn, SaleIn

MOCK_API_DIR = db.ROOT / "data" / "mock_api"
STATIC_DIR = db.ROOT / "static"
DEFAULT_DB = db.ROOT / "data" / "expim.db"
FROM, TO = reports.ALL_TIME

JSON = dict[str, Any]


def get_conn(request: Request) -> Iterator[sqlite3.Connection]:
    conn = db.connect(request.app.state.db_path)
    try:
        yield conn
    finally:
        conn.close()


Conn = Annotated[sqlite3.Connection, Depends(get_conn)]
router = APIRouter(prefix="/api")


@router.get("/meta")
def meta(conn: Conn) -> JSON:
    products = [dict(r) for r in conn.execute("SELECT id, sku, name FROM products ORDER BY name")]
    marketplaces = [dict(r) for r in conn.execute("SELECT code, name FROM marketplaces ORDER BY id")]
    bounds = conn.execute(
        "SELECT MIN(d) AS min_date, MAX(d) AS max_date FROM ("
        " SELECT purchase_date AS d FROM purchases UNION ALL SELECT sale_date FROM sales"
        " UNION ALL SELECT return_date FROM returns)"
    ).fetchone()
    sync = [
        dict(r)
        for r in conn.execute(
            "SELECT m.code, m.name,"
            " (SELECT MAX(b.finished_at) FROM import_batches b"
            "   WHERE b.marketplace_id = m.id AND b.status = 'success') AS last_success_at,"
            " (SELECT b.status FROM import_batches b WHERE b.marketplace_id = m.id"
            "   ORDER BY b.id DESC LIMIT 1) AS last_status"
            " FROM marketplaces m ORDER BY m.id"
        )
    ]
    return {
        "products": products,
        "marketplaces": marketplaces,
        "sync": sync,
        "today": clock.today().isoformat(),
        **dict(bounds),
    }


@router.get("/dashboard")
def dashboard(
    conn: Conn,
    date_from: str = FROM,
    date_to: str = TO,
    compare_from: str | None = None,
    compare_to: str | None = None,
    compare: bool = True,
) -> JSON:
    return reports.dashboard(conn, date_from, date_to, compare_from, compare_to, compare)


@router.get("/returns-report")
def returns_report(conn: Conn, date_from: str = FROM, date_to: str = TO) -> JSON:
    return reports.returns_report(conn, date_from, date_to)


@router.get("/stock")
def stock(conn: Conn, date_to: str = TO) -> JSON:
    return reports.stock(conn, date_to)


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
        raise HTTPException(404, "Продажа не найдена")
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
    try:
        return reports.breakdown(conn, metric, date_from, date_to, product_id, marketplace, expense_type)
    except KeyError:
        raise HTTPException(404, f"Неизвестный показатель: {metric}") from None


@router.post("/purchases", status_code=201)
def add_purchase(conn: Conn, data: PurchaseIn) -> JSON:
    try:
        return {"id": operations.add_purchase(conn, data)}
    except operations.NotFoundError as exc:
        raise HTTPException(404, str(exc)) from exc


@router.post("/sales", status_code=201)
def add_sale(conn: Conn, data: SaleIn) -> JSON:
    try:
        return {"id": operations.add_sale(conn, data)}
    except operations.NotFoundError as exc:
        raise HTTPException(404, str(exc)) from exc
    except LedgerError as exc:
        raise HTTPException(422, str(exc)) from exc


@router.post("/sync")
def sync(conn: Conn) -> JSON:
    return {"results": run_sync(conn, MOCK_API_DIR)}


@router.post("/reset")
def reset(request: Request) -> JSON:
    db.init_db(request.app.state.db_path, reset=True)
    return {"status": "ok"}


def create_app(db_path: str | Path | None = None) -> FastAPI:
    path = Path(db_path or os.environ.get("EXPIM_DB", DEFAULT_DB))
    db.init_db(path)

    app = FastAPI(title="EXPIM — управленческая аналитика", version="0.1.0")
    app.state.db_path = path
    app.include_router(router)
    app.mount("/", StaticFiles(directory=STATIC_DIR, html=True), name="static")
    return app
