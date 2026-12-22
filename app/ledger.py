"""Bridge between stored facts and the pure FIFO engine.

Derived tables (fifo_allocations, return_costs) are rebuilt per product
whenever its facts change. Callers run this inside the same transaction as
the change, so an inconsistent change (e.g. a backdated sale that leaves a
later sale without stock) raises LedgerError and is rolled back as a whole.
"""

import sqlite3

from app.fifo import FifoResult, Purchase, Return, Sale, run_fifo


def load_facts(conn: sqlite3.Connection, product_id: int) -> tuple[list[Purchase], list[Sale], list[Return]]:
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


def compute(conn: sqlite3.Connection, product_id: int, until: str | None = None) -> FifoResult:
    return run_fifo(*load_facts(conn, product_id), until=until)


def recompute_product(conn: sqlite3.Connection, product_id: int) -> None:
    result = compute(conn, product_id)
    conn.execute("DELETE FROM fifo_allocations WHERE product_id = ?", (product_id,))
    conn.execute("DELETE FROM return_costs WHERE product_id = ?", (product_id,))
    conn.executemany(
        "INSERT INTO fifo_allocations (product_id, sale_id, purchase_id, via_return_id, quantity, unit_cost_kop)"
        " VALUES (?, ?, ?, ?, ?, ?)",
        [
            (product_id, a.sale_id, a.purchase_id, a.via_return_id, a.quantity, a.unit_cost_kop)
            for a in result.allocations
        ],
    )
    conn.executemany(
        "INSERT INTO return_costs (product_id, return_id, purchase_id, quantity, unit_cost_kop) VALUES (?, ?, ?, ?, ?)",
        [(product_id, c.return_id, c.purchase_id, c.quantity, c.unit_cost_kop) for c in result.return_costs],
    )


def recompute_all(conn: sqlite3.Connection) -> None:
    for row in conn.execute("SELECT id FROM products").fetchall():
        recompute_product(conn, row["id"])
