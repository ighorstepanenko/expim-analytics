"""Derived FIFO data: fifo_allocations and return_costs."""

import sqlite3

from app.domain.fifo import FifoResult


def replace_for_product(conn: sqlite3.Connection, product_id: int, result: FifoResult) -> None:
    """Replace all derived rows of a product with a fresh FIFO result."""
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
