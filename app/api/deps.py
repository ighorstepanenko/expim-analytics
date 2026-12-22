"""FastAPI dependencies. Tests override them via `app.dependency_overrides`."""

import sqlite3
from collections.abc import Iterator
from datetime import date
from typing import Annotated

from fastapi import Depends, Request

from app.db.connection import connect


def get_conn(request: Request) -> Iterator[sqlite3.Connection]:
    conn = connect(request.app.state.db_path)
    try:
        yield conn
    finally:
        conn.close()


def get_today() -> date:
    return date.today()


Conn = Annotated[sqlite3.Connection, Depends(get_conn)]
Today = Annotated[date, Depends(get_today)]
