"""FIFO ledger: runs the pure engine over stored facts and persists the result.

Callers run `recompute_product` inside the same transaction as the change, so an
inconsistent change (e.g. a backdated sale that leaves a later sale without stock)
raises LedgerError and is rolled back as a whole.
"""

import sqlite3

from app.db.repositories import facts
from app.db.repositories import ledger as ledger_repo
from app.domain.fifo import FifoResult, run_fifo


def compute(conn: sqlite3.Connection, product_id: int, until: str | None = None) -> FifoResult:
    return run_fifo(*facts.fifo_facts(conn, product_id), until=until)


def recompute_product(conn: sqlite3.Connection, product_id: int) -> None:
    ledger_repo.replace_for_product(conn, product_id, compute(conn, product_id))


def recompute_all(conn: sqlite3.Connection) -> None:
    for product in facts.list_products(conn):
        recompute_product(conn, product["id"])
