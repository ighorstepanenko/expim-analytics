"""Import pipeline: fetch -> store raw -> normalize -> idempotent upsert -> FIFO recompute.

Idempotency: every operation is keyed by (marketplace, external_id). A repeated
operation with the same normalized content is skipped; changed content
(retroactive correction by the marketplace) updates the row and triggers a
FIFO recompute of the affected product.
"""

import sqlite3
from dataclasses import asdict, dataclass, field
from datetime import date, timedelta
from typing import Any

from app.db.repositories import facts, imports
from app.domain.fifo import LedgerError
from app.integrations import registry
from app.integrations.clients import ClientFactory
from app.integrations.common import FetchResult, NormalizedReturn, NormalizedSale, return_hash, sale_hash
from app.services import ledger

# Marketplaces revise data retroactively, so every run re-reads a rolling window, not just "new" operations.
SYNC_WINDOW_DAYS = 30


@dataclass
class SyncStats:
    marketplace: str
    inserted: int = 0
    updated: int = 0
    unchanged: int = 0
    skipped: int = 0
    errors: list[str] = field(default_factory=list)
    status: str = "running"


def run_sync(
    conn: sqlite3.Connection, clients: ClientFactory, today: date, window_days: int = SYNC_WINDOW_DAYS
) -> list[dict[str, Any]]:
    """Sync every registered marketplace adapter for the window [today - window_days, today]."""
    date_from = today - timedelta(days=window_days)
    results = []
    for code, adapter_cls in registry.ADAPTERS.items():
        mp_id = facts.marketplace_id(conn, code)
        if mp_id is None:
            results.append(SyncStats(code, status="failed", errors=[f"Площадка {code} не заведена в справочнике"]))
            continue
        data = adapter_cls(clients(code)).fetch(date_from, today)
        results.append(_sync_marketplace(conn, mp_id, code, data))
    return [asdict(stats) for stats in results]


def _sync_marketplace(conn: sqlite3.Connection, mp_id: int, code: str, data: FetchResult) -> SyncStats:
    stats = SyncStats(code)
    try:
        with conn:
            batch_id = imports.start_batch(conn, mp_id)
            affected: set[int] = set()
            for sale in data.sales:
                imports.store_raw_event(conn, batch_id, "sale", sale.external_id, sale.raw)
                _upsert_sale(conn, mp_id, sale, stats, affected)
            for ret in data.returns:
                imports.store_raw_event(conn, batch_id, "return", ret.external_id, ret.raw)
                _upsert_return(conn, mp_id, ret, stats, affected)
            for product_id in affected:
                ledger.recompute_product(conn, product_id)
            stats.status = "success"
            imports.finish_batch(conn, batch_id, asdict(stats))
    except LedgerError as exc:
        stats.errors.append(str(exc))
        stats.status = "failed"
        with conn:
            imports.record_failed_batch(conn, mp_id, asdict(stats))
    return stats


def _upsert_sale(
    conn: sqlite3.Connection, mp_id: int, sale: NormalizedSale, stats: SyncStats, affected: set[int]
) -> None:
    product_id = facts.product_by_listing(conn, mp_id, sale.external_sku)
    if product_id is None:
        stats.skipped += 1
        stats.errors.append(f"Продажа {sale.external_id}: неизвестный товар {sale.external_sku}")
        return
    new_hash = sale_hash(product_id, sale.date, sale.quantity, sale.unit_price_kop)
    existing = facts.find_sale_by_external_id(conn, mp_id, sale.external_id)
    if existing is None:
        facts.insert_sale(
            conn,
            mp_id,
            product_id,
            sale.date,
            sale.quantity,
            sale.unit_price_kop,
            external_id=sale.external_id,
            source="api",
            payload_hash=new_hash,
        )
        stats.inserted += 1
    elif existing["payload_hash"] == new_hash:
        stats.unchanged += 1
        return
    else:
        facts.update_sale(conn, existing["id"], product_id, sale.date, sale.quantity, sale.unit_price_kop, new_hash)
        affected.add(existing["product_id"])  # the product may have changed too
        stats.updated += 1
    affected.add(product_id)


def _upsert_return(
    conn: sqlite3.Connection, mp_id: int, ret: NormalizedReturn, stats: SyncStats, affected: set[int]
) -> None:
    sale = facts.find_sale_by_external_id(conn, mp_id, ret.sale_external_id)
    if sale is None:
        # In production: park in a retry queue until the sale arrives.
        stats.skipped += 1
        stats.errors.append(f"Возврат {ret.external_id}: продажа {ret.sale_external_id} ещё не загружена")
        return
    new_hash = return_hash(sale["id"], ret.date, ret.quantity, ret.disposition, ret.logistics_kop)
    existing = facts.find_return_by_external_id(conn, mp_id, ret.external_id)
    if existing is not None and existing["payload_hash"] == new_hash:
        stats.unchanged += 1
        return
    if existing is None:
        return_id = facts.insert_return(
            conn, sale["id"], mp_id, ret.external_id, ret.date, ret.quantity, ret.disposition, ret.reason, new_hash
        )
        stats.inserted += 1
    else:
        return_id = existing["id"]
        facts.update_return(conn, return_id, sale["id"], ret.date, ret.quantity, ret.disposition, ret.reason, new_hash)
        stats.updated += 1

    facts.upsert_api_expense(
        conn,
        mp_id,
        sale["product_id"],
        sale["id"],
        return_id,
        ret.date,
        "return_logistics",
        ret.logistics_kop,
        external_id=f"return:{ret.external_id}:logistics",
    )
    affected.add(sale["product_id"])
