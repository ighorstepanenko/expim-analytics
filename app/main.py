from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles

from app import config
from app.api.errors import register_error_handlers
from app.api.routes import router
from app.services.seed import init_database


def create_app(db_path: str | Path | None = None) -> FastAPI:
    path = Path(db_path) if db_path else config.db_path()
    init_database(path)

    app = FastAPI(title="EXPIM — управленческая аналитика", version="0.1.0")
    app.state.db_path = path
    register_error_handlers(app)
    app.include_router(router)
    app.mount("/", StaticFiles(directory=config.STATIC_DIR, html=True), name="static")
    return app
