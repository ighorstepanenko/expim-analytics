"""Integration journal: import batches and raw API payloads."""

import hashlib
import json
import sqlite3
from typing import Any

from app.db.connection import Row, insert, rows


def start_batch(conn: sqlite3.Connection, marketplace_id: int) -> int:
    return insert(conn, "INSERT INTO import_batches (marketplace_id) VALUES (?)", (marketplace_id,))


def finish_batch(conn: sqlite3.Connection, batch_id: int, stats: dict[str, Any]) -> None:
    conn.execute(
        "UPDATE import_batches SET status = 'success', finished_at = datetime('now'), stats_json = ? WHERE id = ?",
        (json.dumps(stats, ensure_ascii=False), batch_id),
    )


def record_failed_batch(conn: sqlite3.Connection, marketplace_id: int, stats: dict[str, Any]) -> None:
    conn.execute(
        "INSERT INTO import_batches (marketplace_id, status, finished_at, stats_json)"
        " VALUES (?, 'failed', datetime('now'), ?)",
        (marketplace_id, json.dumps(stats, ensure_ascii=False)),
    )


def store_raw_event(
    conn: sqlite3.Connection, batch_id: int, entity: str, external_id: str, raw: dict[str, Any]
) -> None:
    payload = json.dumps(raw, sort_keys=True, ensure_ascii=False)
    conn.execute(
        "INSERT INTO raw_events (batch_id, entity, external_id, payload_json, payload_hash) VALUES (?, ?, ?, ?, ?)",
        (batch_id, entity, external_id, payload, hashlib.sha256(payload.encode()).hexdigest()),
    )


def last_sync_status(conn: sqlite3.Connection) -> list[Row]:
    """Per marketplace: time of the last successful import and status of the last attempt."""
    return rows(
        conn,
        "SELECT m.code, m.name,"
        " (SELECT MAX(b.finished_at) FROM import_batches b"
        "   WHERE b.marketplace_id = m.id AND b.status = 'success') AS last_success_at,"
        " (SELECT b.status FROM import_batches b WHERE b.marketplace_id = m.id"
        "   ORDER BY b.id DESC LIMIT 1) AS last_status"
        " FROM marketplaces m ORDER BY m.id",
    )
