"""Read-only reporting queries.

The main ones live in db/reports.sql (blocks marked with `-- name: <query>`), so the
SQL attached to the assignment is exactly the SQL the application runs.
"""

import re
import sqlite3
from functools import cache

from app.config import REPORTS_SQL_PATH
from app.db.connection import Row, rows


@cache
def _queries() -> dict[str, str]:
    text = REPORTS_SQL_PATH.read_text(encoding="utf-8")
    parts = re.split(r"^-- name: (\w+)\s*$", text, flags=re.MULTILINE)
    return {parts[i]: parts[i + 1].strip() for i in range(1, len(parts), 2)}


def run(
    conn: sqlite3.Connection,
    name: str,
    date_from: str,
    date_to: str,
    product_id: int | None = None,
    marketplace: str | None = None,
) -> list[Row]:
    """Run a named query from db/reports.sql with the standard filter parameters."""
    params = {"date_from": date_from, "date_to": date_to, "product_id": product_id, "marketplace": marketplace}
    return rows(conn, _queries()[name], params)


def sale_allocations(conn: sqlite3.Connection, sale_id: int) -> list[Row]:
    return rows(
        conn,
        "SELECT pu.purchase_date, fa.via_return_id IS NOT NULL AS via_return, fa.quantity,"
        " fa.unit_cost_kop, fa.quantity * fa.unit_cost_kop AS amount_kop"
        " FROM fifo_allocations fa JOIN purchases pu ON pu.id = fa.purchase_id WHERE fa.sale_id = ? ORDER BY fa.id",
        (sale_id,),
    )


def sale_expenses(conn: sqlite3.Connection, sale_id: int) -> list[Row]:
    return rows(
        conn, "SELECT expense_type, expense_date, amount_kop FROM expenses WHERE sale_id = ? ORDER BY id", (sale_id,)
    )


def sale_returns(conn: sqlite3.Connection, sale_id: int) -> list[Row]:
    return rows(
        conn,
        "SELECT r.id, r.external_id, r.return_date, r.quantity, r.disposition, r.reason,"
        " COALESCE((SELECT SUM(rc.quantity * rc.unit_cost_kop) FROM return_costs rc WHERE rc.return_id = r.id), 0)"
        " AS cost_kop FROM returns r WHERE r.sale_id = ? ORDER BY r.return_date",
        (sale_id,),
    )
