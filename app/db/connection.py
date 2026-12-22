import sqlite3
from collections.abc import Sequence
from pathlib import Path
from typing import Any

Row = dict[str, Any]


def connect(path: str | Path) -> sqlite3.Connection:
    conn = sqlite3.connect(path, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def insert(conn: sqlite3.Connection, sql: str, params: Sequence[Any]) -> int:
    """Execute an INSERT and return the new row id."""
    row_id = conn.execute(sql, params).lastrowid
    if row_id is None:
        raise RuntimeError(f"INSERT returned no row id: {sql}")
    return row_id


def rows(conn: sqlite3.Connection, sql: str, params: Sequence[Any] | Row = ()) -> list[Row]:
    return [dict(r) for r in conn.execute(sql, params)]
