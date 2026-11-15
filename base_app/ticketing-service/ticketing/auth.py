"""Bearer-token authentication and role checks, used as FastAPI dependencies."""

from collections.abc import Callable
from datetime import datetime, timezone

from fastapi import Depends, HTTPException, Request, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy import select
from sqlalchemy.orm import Session

from ticketing.db import get_db
from ticketing.models import ApiSession, Role, User
from ticketing.security import hash_session_token

bearer_scheme = HTTPBearer(auto_error=False)

STAFF_ROLES = frozenset({Role.AGENT, Role.ADMIN})


def _unauthorized() -> HTTPException:
    return HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Not authenticated",
        headers={"WWW-Authenticate": "Bearer"},
    )


def get_current_session(
    credentials: HTTPAuthorizationCredentials | None = Depends(bearer_scheme),
    db: Session = Depends(get_db),
) -> ApiSession:
    """Resolve the bearer token to a live session or raise 401."""
    if credentials is None:
        raise _unauthorized()
    session = db.scalar(
        select(ApiSession).where(
            ApiSession.token_hash == hash_session_token(credentials.credentials),
            ApiSession.revoked_at.is_(None),
        )
    )
    if session is None or session.expires_at <= datetime.now(timezone.utc):
        raise _unauthorized()
    if not session.user.is_active:
        raise _unauthorized()
    return session


def get_current_user(request: Request, session: ApiSession = Depends(get_current_session)) -> User:
    request.state.user_id = session.user_id
    return session.user


def require_roles(*roles: Role) -> Callable[..., User]:
    """Dependency factory, e.g. ``Depends(require_roles(Role.ADMIN))``."""
    allowed = frozenset(roles)

    def dependency(user: User = Depends(get_current_user)) -> User:
        if user.role not in allowed:
            raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Forbidden")
        return user

    return dependency


require_staff = require_roles(*STAFF_ROLES)
require_admin = require_roles(Role.ADMIN)
