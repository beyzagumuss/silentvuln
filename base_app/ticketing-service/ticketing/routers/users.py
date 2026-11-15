from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ticketing.audit import diff, record, snapshot
from ticketing.auth import get_current_user, require_admin, require_staff
from ticketing.db import get_db
from ticketing.models import ApiSession, Organization, User
from ticketing.permissions import is_staff
from ticketing.schemas import UserCreate, UserOut, UserUpdate
from ticketing.security import hash_password

router = APIRouter(prefix="/users", tags=["users"])


@router.post("", response_model=UserOut, status_code=status.HTTP_201_CREATED)
def create_user(
    payload: UserCreate,
    request: Request,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    if (
        payload.organization_id is not None
        and db.get(Organization, payload.organization_id) is None
    ):
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Unknown organization")

    user = User(
        email=payload.email,
        display_name=payload.display_name.strip(),
        role=payload.role,
        organization_id=payload.organization_id,
        password_hash=hash_password(
            payload.password, iterations=request.app.state.settings.password_hash_iterations
        ),
    )
    db.add(user)
    try:
        record(
            db,
            "user.created",
            user,
            actor=admin,
            details={"email": user.email, "role": user.role.value},
        )
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, detail="Email already registered") from None
    db.refresh(user)
    return user


@router.get("", response_model=list[UserOut])
def list_users(
    organization_id: int | None = None,
    _: User = Depends(require_staff),
    db: Session = Depends(get_db),
):
    # TODO: paginate like /tickets once an organization has more than a few hundred users.
    stmt = select(User).order_by(User.id)
    if organization_id is not None:
        stmt = stmt.where(User.organization_id == organization_id)
    return db.scalars(stmt).all()


@router.get("/{user_id}", response_model=UserOut)
def get_user(
    user_id: int,
    current: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if not is_staff(current) and current.id != user_id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Not found")
    user = db.get(User, user_id)
    if user is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Not found")
    return user


@router.patch("/{user_id}", response_model=UserOut)
def update_user(
    user_id: int,
    payload: UserUpdate,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    user = db.get(User, user_id)
    if user is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Not found")
    if payload.is_active is False and user.id == admin.id:
        raise HTTPException(status.HTTP_400_BAD_REQUEST, detail="You cannot deactivate yourself")

    before = snapshot(user, "display_name", "is_active")
    if payload.display_name is not None:
        user.display_name = payload.display_name.strip()
    if payload.is_active is not None:
        user.is_active = payload.is_active
        if not payload.is_active:
            db.execute(
                update(ApiSession)
                .where(ApiSession.user_id == user.id, ApiSession.revoked_at.is_(None))
                .values(revoked_at=datetime.now(timezone.utc))
            )
    changes = diff(before, snapshot(user, "display_name", "is_active"))
    if changes:
        record(db, "user.updated", user, actor=admin, details=changes)
    db.commit()
    db.refresh(user)
    return user
