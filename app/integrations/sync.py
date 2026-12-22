"""Import pipeline: fetch -> store raw -> normalize -> idempotent upsert -> FIFO recompute.

Idempotency: every operation is keyed by (marketplace, external_id). A repeated
operation with the same normalized content is skipped; changed content
(retroactive correction by the marketplace) updates the row and triggers a
FIFO recompute of the affected product.
"""

import hashlib
import json
import sqlite3
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from app import ledger
from app.db import insert
from app.fifo import LedgerError
from app.integrations import ozon, wb
from app.integrations.common import FetchResult, NormalizedReturn, NormalizedSale, return_hash, sale_hash

ADAPTERS = {ozon.MARKETPLACE: ozon.fetch, wb.MARKETPLACE: wb.fetch}


@dataclass
class SyncStats:
    marketplace: str
    inserted: int = 0
    updated: int = 0
    unchanged: int = 0
    skipped: int = 0
    errors: list[str] = field(default_factory=list)
    status: str = "running"


def run_sync(conn: sqlite3.Connection, mock_dir: Path) -> list[dict[str, Any]]:
    return [asdict(_sync_marketplace(conn, code, fetch(mock_dir))) for code, fetch in ADAPTERS.items()]


def _sync_marketplace(conn: sqlite3.Connection, code: str, data: FetchResult) -> SyncStats:
    mp_id = conn.execute("SELECT id FROM marketplaces WHERE code = ?", (code,)).fetchone()["id"]
    stats = SyncStats(code)
    try:
        with conn:
            batch_id = insert(conn, "INSERT INTO import_batches (marketplace_id) VALUES (?)", (mp_id,))
            affected: set[int] = set()
            for sale in data.sales:
                _store_raw(conn, batch_id, "sale", sale.external_id, sale.raw)
                _upsert_sale(conn, mp_id, sale, stats, affected)
            for ret in data.returns:
                _store_raw(conn, batch_id, "return", ret.external_id, ret.raw)
                _upsert_return(conn, mp_id, ret, stats, affected)
            for product_id in affected:
                ledger.recompute_product(conn, product_id)
            conn.execute(
                "UPDATE import_batches SET status = 'success', finished_at = datetime('now'), stats_json = ?"
                " WHERE id = ?",
                (json.dumps(asdict(stats), ensure_ascii=False), batch_id),
            )
    except LedgerError as exc:
        stats.errors.append(str(exc))
        stats.status = "failed"
        with conn:
            conn.execute(
                "INSERT INTO import_batches (marketplace_id, status, finished_at, stats_json)"
                " VALUES (?, 'failed', datetime('now'), ?)",
                (mp_id, json.dumps(asdict(stats), ensure_ascii=False)),
            )
        return stats
    stats.status = "success"
    return stats


def _store_raw(conn: sqlite3.Connection, batch_id: int, entity: str, external_id: str, raw: dict[str, Any]) -> None:
    payload = json.dumps(raw, sort_keys=True, ensure_ascii=False)
    conn.execute(
        "INSERT INTO raw_events (batch_id, entity, external_id, payload_json, payload_hash) VALUES (?, ?, ?, ?, ?)",
        (batch_id, entity, external_id, payload, hashlib.sha256(payload.encode()).hexdigest()),
    )


def _upsert_sale(
    conn: sqlite3.Connection, mp_id: int, sale: NormalizedSale, stats: SyncStats, affected: set[int]
) -> None:
    listing = conn.execute(
        "SELECT product_id FROM product_listings WHERE marketplace_id = ? AND external_sku = ?",
        (mp_id, sale.external_sku),
    ).fetchone()
    if listing is None:
        stats.skipped += 1
        stats.errors.append(f"Продажа {sale.external_id}: неизвестный товар {sale.external_sku}")
        return
    product_id = listing["product_id"]
    new_hash = sale_hash(product_id, sale.date, sale.quantity, sale.unit_price_kop)
    existing = conn.execute(
        "SELECT id, product_id, payload_hash FROM sales WHERE marketplace_id = ? AND external_id = ?",
        (mp_id, sale.external_id),
    ).fetchone()
    if existing is None:
        conn.execute(
            "INSERT INTO sales (marketplace_id, product_id, external_id, sale_date, quantity, unit_price_kop,"
            " source, payload_hash) VALUES (?, ?, ?, ?, ?, ?, 'api', ?)",
            (mp_id, product_id, sale.external_id, sale.date, sale.quantity, sale.unit_price_kop, new_hash),
        )
        stats.inserted += 1
    elif existing["payload_hash"] == new_hash:
        stats.unchanged += 1
        return
    else:
        conn.execute(
            "UPDATE sales SET product_id = ?, sale_date = ?, quantity = ?, unit_price_kop = ?, payload_hash = ?,"
            " updated_at = datetime('now') WHERE id = ?",
            (product_id, sale.date, sale.quantity, sale.unit_price_kop, new_hash, existing["id"]),
        )
        affected.add(existing["product_id"])
        stats.updated += 1
    affected.add(product_id)


def _upsert_return(
    conn: sqlite3.Connection, mp_id: int, ret: NormalizedReturn, stats: SyncStats, affected: set[int]
) -> None:
    sale = conn.execute(
        "SELECT id, product_id FROM sales WHERE marketplace_id = ? AND external_id = ?",
        (mp_id, ret.sale_external_id),
    ).fetchone()
    if sale is None:
        # In production: park in a retry queue until the sale arrives.
        stats.skipped += 1
        stats.errors.append(f"Возврат {ret.external_id}: продажа {ret.sale_external_id} ещё не загружена")
        return
    new_hash = return_hash(sale["id"], ret.date, ret.quantity, ret.disposition, ret.logistics_kop)
    existing = conn.execute(
        "SELECT id, payload_hash FROM returns WHERE marketplace_id = ? AND external_id = ?",
        (mp_id, ret.external_id),
    ).fetchone()
    if existing is not None and existing["payload_hash"] == new_hash:
        stats.unchanged += 1
        return
    if existing is None:
        return_id = insert(
            conn,
            "INSERT INTO returns (sale_id, marketplace_id, external_id, return_date, quantity, disposition, reason,"
            " source, payload_hash) VALUES (?, ?, ?, ?, ?, ?, ?, 'api', ?)",
            (sale["id"], mp_id, ret.external_id, ret.date, ret.quantity, ret.disposition, ret.reason, new_hash),
        )
        stats.inserted += 1
    else:
        return_id = existing["id"]
        conn.execute(
            "UPDATE returns SET sale_id = ?, return_date = ?, quantity = ?, disposition = ?, reason = ?,"
            " payload_hash = ? WHERE id = ?",
            (sale["id"], ret.date, ret.quantity, ret.disposition, ret.reason, new_hash, return_id),
        )
        stats.updated += 1

    conn.execute(
        "INSERT INTO expenses (marketplace_id, product_id, sale_id, return_id, expense_date, expense_type,"
        " amount_kop, external_id, source) VALUES (?, ?, ?, ?, ?, 'return_logistics', ?, ?, 'api')"
        " ON CONFLICT (marketplace_id, external_id) DO UPDATE SET"
        " expense_date = excluded.expense_date, amount_kop = excluded.amount_kop",
        (
            mp_id,
            sale["product_id"],
            sale["id"],
            return_id,
            ret.date,
            ret.logistics_kop,
            f"return:{ret.external_id}:logistics",
        ),
    )
    affected.add(sale["product_id"])
