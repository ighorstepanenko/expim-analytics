from pathlib import Path

from app.config import SCHEMA_PATH
from app.db.connection import connect


def create_schema(path: Path, reset: bool = False) -> None:
    """Create the database file and tables (idempotent). `reset` drops the existing file first."""
    if reset and path.exists():
        path.unlink()
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = connect(path)
    try:
        conn.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))
    finally:
        conn.close()
