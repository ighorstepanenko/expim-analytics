"""Manual write operations. Each change and the FIFO recompute run in one transaction."""

import sqlite3
from collections.abc import Mapping
from datetime import date

from app.db.repositories import facts
from app.domain.errors import InvalidOperationError, NotFoundError
from app.domain.money import to_kop
from app.services import ledger

SALE_EXPENSE_TYPES = ("commission", "logistics", "ads")


def _ensure_not_in_future(operation_date: date, today: date) -> None:
    if operation_date > today:
        raise InvalidOperationError("Дата операции не может быть в будущем")


def _ensure_product(conn: sqlite3.Connection, product_id: int) -> None:
    if not facts.product_exists(conn, product_id):
        raise NotFoundError(f"Товар {product_id} не найден")


def add_purchase(
    conn: sqlite3.Connection,
    *,
    product_id: int,
    purchase_date: date,
    quantity: int,
    unit_cost: float,
    today: date,
) -> int:
    _ensure_not_in_future(purchase_date, today)
    _ensure_product(conn, product_id)
    with conn:
        purchase_id = facts.insert_purchase(conn, product_id, purchase_date.isoformat(), quantity, to_kop(unit_cost))
        ledger.recompute_product(conn, product_id)
    return purchase_id


def add_sale(
    conn: sqlite3.Connection,
    *,
    marketplace: str,
    product_id: int,
    sale_date: date,
    quantity: int,
    unit_price: float,
    expenses: Mapping[str, float],
    today: date,
) -> int:
    _ensure_not_in_future(sale_date, today)
    _ensure_product(conn, product_id)
    marketplace_id = facts.marketplace_id(conn, marketplace)
    if marketplace_id is None:
        raise NotFoundError(f"Площадка {marketplace} не найдена")
    day = sale_date.isoformat()
    with conn:  # rolled back if FIFO fails (not enough stock now or for a later sale)
        sale_id = facts.insert_sale(conn, marketplace_id, product_id, day, quantity, to_kop(unit_price))
        for expense_type in SALE_EXPENSE_TYPES:
            amount = expenses.get(expense_type, 0)
            if amount:
                facts.insert_expense(conn, marketplace_id, product_id, sale_id, day, expense_type, to_kop(amount))
        ledger.recompute_product(conn, product_id)
    return sale_id
