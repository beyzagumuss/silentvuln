from datetime import datetime, timedelta, timezone

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import select, update
from sqlalchemy.orm import Session

from ticketing.audit import record
from ticketing.auth import get_current_session, get_current_user
from ticketing.db import get_db
from ticketing.models import ApiSession, User
from ticketing.schemas import LoginRequest, PasswordChange, TokenResponse, UserOut
from ticketing.security import (
    hash_password,
    hash_session_token,
    needs_rehash,
    new_session_token,
    verify_password,
)

router = APIRouter(prefix="/auth", tags=["auth"])

_DUMMY_HASH: dict[int, str] = {}


def _dummy_hash(iterations: int) -> str:
    if iterations not in _DUMMY_HASH:
        _DUMMY_HASH[iterations] = hash_password(new_session_token(), iterations=iterations)
    return _DUMMY_HASH[iterations]


def _check_login_rate(request: Request, email: str) -> None:
    limiter = request.app.state.login_limiter
    client = request.client.host if request.client else "unknown"
    retry_after = limiter.hit(f"{client}|{email}")
    if retry_after is not None:
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many login attempts, try again later",
            headers={"Retry-After": str(retry_after)},
        )


@router.post("/login", response_model=TokenResponse)
def login(payload: LoginRequest, request: Request, db: Session = Depends(get_db)):
    """Exchange email and password for a bearer token."""
    settings = request.app.state.settings
    _check_login_rate(request, payload.email)
    user = db.scalar(select(User).where(User.email == payload.email))

    if user is None:
        # Hash anyway so unknown emails take as long as wrong passwords.
        verify_password(payload.password, _dummy_hash(settings.password_hash_iterations))
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, detail="Invalid email or password")
    if not verify_password(payload.password, user.password_hash) or not user.is_active:
        record(db, "auth.login_failed", user, actor=None)
        db.commit()
        raise HTTPException(status.HTTP_401_UNAUTHORIZED, detail="Invalid email or password")

    # Old hashes get upgraded the next time the user logs in.
    if needs_rehash(user.password_hash, iterations=settings.password_hash_iterations):
        user.password_hash = hash_password(
            payload.password, iterations=settings.password_hash_iterations
        )

    now = datetime.now(timezone.utc)
    token = new_session_token()
    session = ApiSession(
        user_id=user.id,
        token_hash=hash_session_token(token),
        created_at=now,
        expires_at=now + timedelta(hours=settings.session_ttl_hours),
    )
    user.last_login_at = now
    db.add(session)
    record(db, "auth.login", user, actor=user)
    db.commit()
    return TokenResponse(access_token=token, expires_at=session.expires_at)


@router.post("/logout", status_code=status.HTTP_204_NO_CONTENT)
def logout(
    session: ApiSession = Depends(get_current_session), db: Session = Depends(get_db)
) -> None:
    session.revoked_at = datetime.now(timezone.utc)
    record(db, "auth.logout", session.user, actor=session.user)
    db.commit()


@router.get("/me", response_model=UserOut)
def me(user: User = Depends(get_current_user)):
    return user


@router.post("/password", status_code=status.HTTP_204_NO_CONTENT)
def change_password(
    payload: PasswordChange,
    request: Request,
    session: ApiSession = Depends(get_current_session),
    db: Session = Depends(get_db),
) -> None:
    retry_after = request.app.state.password_limiter.hit(f"user:{session.user_id}")
    if retry_after is not None:
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many attempts, try again later",
            headers={"Retry-After": str(retry_after)},
        )
    user = db.get(User, session.user_id)
    if not verify_password(payload.current_password, user.password_hash):
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail="Current password is incorrect")

    user.password_hash = hash_password(
        payload.new_password, iterations=request.app.state.settings.password_hash_iterations
    )
    db.execute(
        update(ApiSession)
        .where(
            ApiSession.user_id == user.id,
            ApiSession.id != session.id,
            ApiSession.revoked_at.is_(None),
        )
        .values(revoked_at=datetime.now(timezone.utc))
    )
    record(db, "auth.password_changed", user, actor=user)
    db.commit()
