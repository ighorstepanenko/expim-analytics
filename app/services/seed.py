"""Database bootstrap: schema + assignment test data (data/seed.json)."""

import json
import sqlite3
from pathlib import Path
from typing import Any

from app.config import SEED_PATH
from app.db.connection import connect
from app.db.repositories import facts
from app.db.schema import create_schema
from app.domain.money import to_kop
from app.integrations.common import sale_hash
from app.services import ledger


def init_database(path: Path, reset: bool = False) -> None:
    """Create the schema and load the seed data if the database is empty."""
    create_schema(path, reset=reset)
    conn = connect(path)
    try:
        if not facts.has_marketplaces(conn):
            with conn:
                load_seed(conn, json.loads(SEED_PATH.read_text(encoding="utf-8")))
    finally:
        conn.close()


def load_seed(conn: sqlite3.Connection, data: dict[str, Any]) -> None:
    mp_ids = {mp["code"]: facts.insert_marketplace(conn, mp["code"], mp["name"]) for mp in data["marketplaces"]}

    product_ids: dict[str, int] = {}
    for p in data["products"]:
        product_id = facts.insert_product(conn, p["sku"], p["name"])
        product_ids[p["sku"]] = product_id
        for mp_code, external_sku in p.get("listings", {}).items():
            facts.insert_listing(conn, product_id, mp_ids[mp_code], external_sku)

    for pu in data["purchases"]:
        facts.insert_purchase(
            conn, product_ids[pu["sku"]], pu["date"], pu["quantity"], to_kop(pu["unit_cost"]), source="seed"
        )

    # Seed sales imitate already imported marketplace operations: same external ids and
    # hashes as the mock API, so the first sync reports them as unchanged.
    for s in data["sales"]:
        product_id = product_ids[s["sku"]]
        mp_id = mp_ids[s["marketplace"]]
        price_kop = to_kop(s["unit_price"])
        sale_id = facts.insert_sale(
            conn,
            mp_id,
            product_id,
            s["date"],
            s["quantity"],
            price_kop,
            external_id=s["external_id"],
            source="api",
            payload_hash=sale_hash(product_id, s["date"], s["quantity"], price_kop),
        )
        for expense_type, amount in s.get("expenses", {}).items():
            facts.insert_expense(conn, mp_id, product_id, sale_id, s["date"], expense_type, to_kop(amount), "seed")

    ledger.recompute_all(conn)
