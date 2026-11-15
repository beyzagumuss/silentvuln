"""Application factory. ``ticketing.main:app`` is what uvicorn serves."""

from fastapi import APIRouter, Depends, FastAPI
from sqlalchemy import text
from sqlalchemy.orm import Session, sessionmaker

from ticketing import __version__, models  # noqa: F401
from ticketing.config import Settings, get_settings
from ticketing.db import get_db, make_engine
from ticketing.errors import install_error_handlers
from ticketing.observability import configure_logging, install_request_context
from ticketing.ratelimit import RateLimiter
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
    """Build the app. Tests pass their own ``Settings``."""
    settings = settings or get_settings()
    configure_logging(settings.log_level, settings.log_format)
    engine = make_engine(settings.database_url)

    app = FastAPI(title="Ticketing Service", version=__version__)
    app.state.settings = settings
    app.state.engine = engine
    app.state.session_factory = sessionmaker(bind=engine, autoflush=False, expire_on_commit=False)
    app.state.login_limiter = RateLimiter(
        settings.login_rate_limit, settings.login_rate_window_seconds
    )
    app.state.password_limiter = RateLimiter(
        settings.login_rate_limit, settings.login_rate_window_seconds
    )
    install_error_handlers(app)
    install_request_context(app)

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
