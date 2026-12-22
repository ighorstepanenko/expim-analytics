import json
import sqlite3
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from app import ledger
from app.integrations.common import sale_hash
from app.money import to_kop

ROOT = Path(__file__).resolve().parent.parent
SCHEMA_PATH = ROOT / "db" / "schema.sql"
SEED_PATH = ROOT / "data" / "seed.json"


def insert(conn: sqlite3.Connection, sql: str, params: Sequence[Any]) -> int:
    """Execute an INSERT and return the new row id."""
    row_id = conn.execute(sql, params).lastrowid
    if row_id is None:
        raise RuntimeError(f"INSERT returned no row id: {sql}")
    return row_id


def connect(path: str | Path) -> sqlite3.Connection:
    conn = sqlite3.connect(path, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def init_db(path: str | Path, reset: bool = False) -> None:
    path = Path(path)
    if reset and path.exists():
        path.unlink()
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = connect(path)
    try:
        conn.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))
        if conn.execute("SELECT COUNT(*) FROM marketplaces").fetchone()[0] == 0:
            with conn:
                seed(conn, json.loads(SEED_PATH.read_text(encoding="utf-8")))
    finally:
        conn.close()


def seed(conn: sqlite3.Connection, data: dict[str, Any]) -> None:
    mp_ids: dict[str, int] = {}
    for mp in data["marketplaces"]:
        mp_ids[mp["code"]] = insert(
            conn, "INSERT INTO marketplaces (code, name) VALUES (?, ?)", (mp["code"], mp["name"])
        )

    product_ids: dict[str, int] = {}
    for p in data["products"]:
        product_id = insert(conn, "INSERT INTO products (sku, name) VALUES (?, ?)", (p["sku"], p["name"]))
        product_ids[p["sku"]] = product_id
        for mp_code, external_sku in p.get("listings", {}).items():
            conn.execute(
                "INSERT INTO product_listings (product_id, marketplace_id, external_sku) VALUES (?, ?, ?)",
                (product_id, mp_ids[mp_code], external_sku),
            )

    for pu in data["purchases"]:
        conn.execute(
            "INSERT INTO purchases (product_id, purchase_date, quantity, unit_cost_kop, source)"
            " VALUES (?, ?, ?, ?, 'seed')",
            (product_ids[pu["sku"]], pu["date"], pu["quantity"], to_kop(pu["unit_cost"])),
        )

    for s in data["sales"]:
        product_id = product_ids[s["sku"]]
        price_kop = to_kop(s["unit_price"])
        sale_id = insert(
            conn,
            "INSERT INTO sales (marketplace_id, product_id, external_id, sale_date, quantity,"
            " unit_price_kop, source, payload_hash) VALUES (?, ?, ?, ?, ?, ?, 'api', ?)",
            (
                mp_ids[s["marketplace"]],
                product_id,
                s["external_id"],
                s["date"],
                s["quantity"],
                price_kop,
                sale_hash(product_id, s["date"], s["quantity"], price_kop),
            ),
        )
        for expense_type, amount in s.get("expenses", {}).items():
            conn.execute(
                "INSERT INTO expenses (marketplace_id, product_id, sale_id, expense_date, expense_type,"
                " amount_kop, source) VALUES (?, ?, ?, ?, ?, ?, 'seed')",
                (mp_ids[s["marketplace"]], product_id, sale_id, s["date"], expense_type, to_kop(amount)),
            )

    ledger.recompute_all(conn)
