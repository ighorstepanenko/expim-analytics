"""Reference data the UI needs on start: products, marketplaces, data range, sync status."""

import sqlite3
from datetime import date

from app.db.connection import Row
from app.db.repositories import facts, imports


def app_meta(conn: sqlite3.Connection, today: date) -> Row:
    return {
        "products": facts.list_products(conn),
        "marketplaces": facts.list_marketplaces(conn),
        "sync": imports.last_sync_status(conn),
        "today": today.isoformat(),
        **facts.date_bounds(conn),
    }
