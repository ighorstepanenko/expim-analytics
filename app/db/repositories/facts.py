"""Reference data and business facts: products, marketplaces, purchases, sales, returns, expenses."""

import sqlite3

from app.db.connection import Row, insert, rows
from app.domain.fifo import Purchase, Return, Sale

# --- reference data ---------------------------------------------------------


def insert_marketplace(conn: sqlite3.Connection, code: str, name: str) -> int:
    return insert(conn, "INSERT INTO marketplaces (code, name) VALUES (?, ?)", (code, name))


def insert_product(conn: sqlite3.Connection, sku: str, name: str) -> int:
    return insert(conn, "INSERT INTO products (sku, name) VALUES (?, ?)", (sku, name))


def insert_listing(conn: sqlite3.Connection, product_id: int, marketplace_id: int, external_sku: str) -> None:
    conn.execute(
        "INSERT INTO product_listings (product_id, marketplace_id, external_sku) VALUES (?, ?, ?)",
        (product_id, marketplace_id, external_sku),
    )


def has_marketplaces(conn: sqlite3.Connection) -> bool:
    return conn.execute("SELECT 1 FROM marketplaces LIMIT 1").fetchone() is not None


def list_marketplaces(conn: sqlite3.Connection) -> list[Row]:
    return rows(conn, "SELECT code, name FROM marketplaces ORDER BY id")


def marketplace_id(conn: sqlite3.Connection, code: str) -> int | None:
    row = conn.execute("SELECT id FROM marketplaces WHERE code = ?", (code,)).fetchone()
    return None if row is None else int(row["id"])


def list_products(conn: sqlite3.Connection) -> list[Row]:
    return rows(conn, "SELECT id, sku, name FROM products ORDER BY name")


def product_exists(conn: sqlite3.Connection, product_id: int) -> bool:
    return conn.execute("SELECT 1 FROM products WHERE id = ?", (product_id,)).fetchone() is not None


def product_by_listing(conn: sqlite3.Connection, marketplace_id: int, external_sku: str) -> int | None:
    row = conn.execute(
        "SELECT product_id FROM product_listings WHERE marketplace_id = ? AND external_sku = ?",
        (marketplace_id, external_sku),
    ).fetchone()
    return None if row is None else int(row["product_id"])


def date_bounds(conn: sqlite3.Connection) -> Row:
    """Earliest and latest date of any operation."""
    return dict(
        conn.execute(
            "SELECT MIN(d) AS min_date, MAX(d) AS max_date FROM ("
            " SELECT purchase_date AS d FROM purchases UNION ALL SELECT sale_date FROM sales"
            " UNION ALL SELECT return_date FROM returns)"
        ).fetchone()
    )


# --- purchases ------------------------------------------------------------------


def insert_purchase(
    conn: sqlite3.Connection,
    product_id: int,
    purchase_date: str,
    quantity: int,
    unit_cost_kop: int,
    source: str = "manual",
) -> int:
    return insert(
        conn,
        "INSERT INTO purchases (product_id, purchase_date, quantity, unit_cost_kop, source) VALUES (?, ?, ?, ?, ?)",
        (product_id, purchase_date, quantity, unit_cost_kop, source),
    )


def purchase_dates(conn: sqlite3.Connection, product_id: int) -> dict[int, str]:
    return {
        r["id"]: r["purchase_date"]
        for r in conn.execute("SELECT id, purchase_date FROM purchases WHERE product_id = ?", (product_id,))
    }


# --- sales ----------------------------------------------------------------------


def insert_sale(
    conn: sqlite3.Connection,
    marketplace_id: int,
    product_id: int,
    sale_date: str,
    quantity: int,
    unit_price_kop: int,
    external_id: str | None = None,
    source: str = "manual",
    payload_hash: str | None = None,
) -> int:
    return insert(
        conn,
        "INSERT INTO sales (marketplace_id, product_id, external_id, sale_date, quantity, unit_price_kop,"
        " source, payload_hash) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        (marketplace_id, product_id, external_id, sale_date, quantity, unit_price_kop, source, payload_hash),
    )


def find_sale_by_external_id(conn: sqlite3.Connection, marketplace_id: int, external_id: str) -> Row | None:
    row = conn.execute(
        "SELECT id, product_id, payload_hash FROM sales WHERE marketplace_id = ? AND external_id = ?",
        (marketplace_id, external_id),
    ).fetchone()
    return None if row is None else dict(row)


def update_sale(
    conn: sqlite3.Connection,
    sale_id: int,
    product_id: int,
    sale_date: str,
    quantity: int,
    unit_price_kop: int,
    payload_hash: str,
) -> None:
    conn.execute(
        "UPDATE sales SET product_id = ?, sale_date = ?, quantity = ?, unit_price_kop = ?, payload_hash = ?,"
        " updated_at = datetime('now') WHERE id = ?",
        (product_id, sale_date, quantity, unit_price_kop, payload_hash, sale_id),
    )


# --- returns --------------------------------------------------------------------


def find_return_by_external_id(conn: sqlite3.Connection, marketplace_id: int, external_id: str) -> Row | None:
    row = conn.execute(
        "SELECT id, payload_hash FROM returns WHERE marketplace_id = ? AND external_id = ?",
        (marketplace_id, external_id),
    ).fetchone()
    return None if row is None else dict(row)


def insert_return(
    conn: sqlite3.Connection,
    sale_id: int,
    marketplace_id: int,
    external_id: str,
    return_date: str,
    quantity: int,
    disposition: str,
    reason: str | None,
    payload_hash: str,
) -> int:
    return insert(
        conn,
        "INSERT INTO returns (sale_id, marketplace_id, external_id, return_date, quantity, disposition, reason,"
        " source, payload_hash) VALUES (?, ?, ?, ?, ?, ?, ?, 'api', ?)",
        (sale_id, marketplace_id, external_id, return_date, quantity, disposition, reason, payload_hash),
    )


def update_return(
    conn: sqlite3.Connection,
    return_id: int,
    sale_id: int,
    return_date: str,
    quantity: int,
    disposition: str,
    reason: str | None,
    payload_hash: str,
) -> None:
    conn.execute(
        "UPDATE returns SET sale_id = ?, return_date = ?, quantity = ?, disposition = ?, reason = ?,"
        " payload_hash = ? WHERE id = ?",
        (sale_id, return_date, quantity, disposition, reason, payload_hash, return_id),
    )


# --- expenses -------------------------------------------------------------------


def insert_expense(
    conn: sqlite3.Connection,
    marketplace_id: int,
    product_id: int,
    sale_id: int | None,
    expense_date: str,
    expense_type: str,
    amount_kop: int,
    source: str = "manual",
) -> None:
    conn.execute(
        "INSERT INTO expenses (marketplace_id, product_id, sale_id, expense_date, expense_type, amount_kop, source)"
        " VALUES (?, ?, ?, ?, ?, ?, ?)",
        (marketplace_id, product_id, sale_id, expense_date, expense_type, amount_kop, source),
    )


def upsert_api_expense(
    conn: sqlite3.Connection,
    marketplace_id: int,
    product_id: int,
    sale_id: int,
    return_id: int | None,
    expense_date: str,
    expense_type: str,
    amount_kop: int,
    external_id: str,
) -> None:
    """Expense coming from a marketplace API, idempotent by (marketplace, external_id)."""
    conn.execute(
        "INSERT INTO expenses (marketplace_id, product_id, sale_id, return_id, expense_date, expense_type,"
        " amount_kop, external_id, source) VALUES (?, ?, ?, ?, ?, ?, ?, ?, 'api')"
        " ON CONFLICT (marketplace_id, external_id) DO UPDATE SET"
        " expense_date = excluded.expense_date, amount_kop = excluded.amount_kop",
        (marketplace_id, product_id, sale_id, return_id, expense_date, expense_type, amount_kop, external_id),
    )


# --- input for the FIFO engine ----------------------------------------------------


def fifo_facts(conn: sqlite3.Connection, product_id: int) -> tuple[list[Purchase], list[Sale], list[Return]]:
    purchases = [
        Purchase(r["id"], r["purchase_date"], r["quantity"], r["unit_cost_kop"])
        for r in conn.execute(
            "SELECT id, purchase_date, quantity, unit_cost_kop FROM purchases WHERE product_id = ?", (product_id,)
        )
    ]
    sales = [
        Sale(r["id"], r["sale_date"], r["quantity"])
        for r in conn.execute("SELECT id, sale_date, quantity FROM sales WHERE product_id = ?", (product_id,))
    ]
    returns = [
        Return(r["id"], r["sale_id"], r["return_date"], r["quantity"], r["disposition"])
        for r in conn.execute(
            "SELECT r.id, r.sale_id, r.return_date, r.quantity, r.disposition"
            " FROM returns r JOIN sales s ON s.id = r.sale_id WHERE s.product_id = ?",
            (product_id,),
        )
    ]
    return purchases, sales, returns
