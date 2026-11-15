from fastapi import APIRouter, Depends, FastAPI
from sqlalchemy import text
from sqlalchemy.orm import Session, sessionmaker

from ticketing import __version__, models  # noqa: F401
from ticketing.config import Settings, get_settings
from ticketing.db import get_db, make_engine
from ticketing.routers import (
    audit,
    auth,
    macros,
    notifications,
    organizations,
    sla,
    tags,
    tickets,
    users,
)


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    engine = make_engine(settings.database_url)

    app = FastAPI(title="Ticketing Service", version=__version__)
    app.state.settings = settings
    app.state.engine = engine
    app.state.session_factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)

    api = APIRouter(prefix="/api/v1")
    api.include_router(auth.router)
    api.include_router(organizations.router)
    api.include_router(users.router)
    api.include_router(tickets.router)
    api.include_router(tags.router)
    api.include_router(sla.router)
    api.include_router(macros.router)
    api.include_router(notifications.router)
    api.include_router(audit.router)
    app.include_router(api)

    @app.get("/health")
    def health(db: Session = Depends(get_db)) -> dict[str, str]:
        db.execute(text("SELECT 1"))
        return {"status": "ok", "database": "ok"}

    return app


app = create_app()
