"""Project paths and settings."""

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

SCHEMA_PATH = ROOT / "db" / "schema.sql"
REPORTS_SQL_PATH = ROOT / "db" / "reports.sql"
SEED_PATH = ROOT / "data" / "seed.json"
MOCK_API_DIR = ROOT / "data" / "mock_api"
STATIC_DIR = ROOT / "static"
DEFAULT_DB_PATH = ROOT / "data" / "expim.db"


def db_path() -> Path:
    return Path(os.environ.get("EXPIM_DB", DEFAULT_DB_PATH))
