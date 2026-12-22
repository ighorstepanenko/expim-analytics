import json
import sqlite3
from pathlib import Path

from app import ledger
from app.integrations.common import sale_hash

ROOT = Path(__file__).resolve().parent.parent
SCHEMA_PATH = ROOT / "db" / "schema.sql"
SEED_PATH = ROOT / "data" / "seed.json"


def to_kop(rub: float | int | str) -> int:
    return int(round(float(rub) * 100))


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


def seed(conn: sqlite3.Connection, data: dict) -> None:
    mp_ids = {}
    for mp in data["marketplaces"]:
        cur = conn.execute("INSERT INTO marketplaces (code, name) VALUES (?, ?)", (mp["code"], mp["name"]))
        mp_ids[mp["code"]] = cur.lastrowid

    product_ids = {}
    for p in data["products"]:
        cur = conn.execute("INSERT INTO products (sku, name) VALUES (?, ?)", (p["sku"], p["name"]))
        product_ids[p["sku"]] = cur.lastrowid
        for mp_code, external_sku in p.get("listings", {}).items():
            conn.execute(
                "INSERT INTO product_listings (product_id, marketplace_id, external_sku) VALUES (?, ?, ?)",
                (cur.lastrowid, mp_ids[mp_code], external_sku),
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
        cur = conn.execute(
            "INSERT INTO sales (marketplace_id, product_id, external_id, sale_date, quantity,"
            " unit_price_kop, source, payload_hash) VALUES (?, ?, ?, ?, ?, ?, 'api', ?)",
            (
                mp_ids[s["marketplace"]], product_id, s["external_id"], s["date"], s["quantity"], price_kop,
                sale_hash(product_id, s["date"], s["quantity"], price_kop),
            ),
        )
        for expense_type, amount in s.get("expenses", {}).items():
            conn.execute(
                "INSERT INTO expenses (marketplace_id, product_id, sale_id, expense_date, expense_type,"
                " amount_kop, source) VALUES (?, ?, ?, ?, ?, ?, 'seed')",
                (mp_ids[s["marketplace"]], product_id, cur.lastrowid, s["date"], expense_type, to_kop(amount)),
            )

    ledger.recompute_all(conn)
