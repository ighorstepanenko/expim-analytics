"""Write operations. Each change and the FIFO recompute run in one transaction."""

import sqlite3

from app import ledger
from app.db import insert
from app.models import PurchaseIn, SaleIn
from app.money import to_kop


class NotFoundError(LookupError):
    pass


def _product_exists(conn: sqlite3.Connection, product_id: int) -> None:
    if conn.execute("SELECT 1 FROM products WHERE id = ?", (product_id,)).fetchone() is None:
        raise NotFoundError(f"Товар {product_id} не найден")


def add_purchase(conn: sqlite3.Connection, data: PurchaseIn) -> int:
    _product_exists(conn, data.product_id)
    with conn:
        purchase_id = insert(
            conn,
            "INSERT INTO purchases (product_id, purchase_date, quantity, unit_cost_kop) VALUES (?, ?, ?, ?)",
            (data.product_id, data.purchase_date.isoformat(), data.quantity, to_kop(data.unit_cost)),
        )
        ledger.recompute_product(conn, data.product_id)
    return purchase_id


def add_sale(conn: sqlite3.Connection, data: SaleIn) -> int:
    _product_exists(conn, data.product_id)
    mp = conn.execute("SELECT id FROM marketplaces WHERE code = ?", (data.marketplace,)).fetchone()
    if mp is None:
        raise NotFoundError(f"Площадка {data.marketplace} не найдена")
    sale_date = data.sale_date.isoformat()
    with conn:  # rolled back if FIFO fails (not enough stock now or for a later sale)
        sale_id = insert(
            conn,
            "INSERT INTO sales (marketplace_id, product_id, sale_date, quantity, unit_price_kop)"
            " VALUES (?, ?, ?, ?, ?)",
            (mp["id"], data.product_id, sale_date, data.quantity, to_kop(data.unit_price)),
        )
        for expense_type in ("commission", "logistics", "ads"):
            amount = getattr(data, expense_type)
            if amount:
                conn.execute(
                    "INSERT INTO expenses (marketplace_id, product_id, sale_id, expense_date, expense_type, amount_kop)"
                    " VALUES (?, ?, ?, ?, ?, ?)",
                    (mp["id"], data.product_id, sale_id, sale_date, expense_type, to_kop(amount)),
                )
        ledger.recompute_product(conn, data.product_id)
    return sale_id
