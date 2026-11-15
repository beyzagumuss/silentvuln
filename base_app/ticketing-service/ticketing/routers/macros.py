from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ticketing.audit import record
from ticketing.auth import require_admin, require_staff
from ticketing.db import get_db
from ticketing.models import Macro, Role, User
from ticketing.schemas import MacroCreate, MacroOut, MacroUpdate
from ticketing.ticket_ops import resolve_tags

router = APIRouter(prefix="/macros", tags=["macros"])


def _get_macro(db: Session, macro_id: int) -> Macro:
    macro = db.get(Macro, macro_id)
    if macro is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Not found")
    return macro


def _commit_or_conflict(db: Session) -> None:
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status.HTTP_409_CONFLICT, detail="A macro with this title already exists"
        ) from None


@router.get("", response_model=list[MacroOut])
def list_macros(
    include_inactive: bool = False,
    user: User = Depends(require_staff),
    db: Session = Depends(get_db),
):
    stmt = select(Macro).order_by(Macro.title)
    if not (include_inactive and user.role == Role.ADMIN):
        stmt = stmt.where(Macro.is_active.is_(True))
    return db.scalars(stmt).all()


@router.get("/{macro_id}", response_model=MacroOut)
def get_macro(macro_id: int, _: User = Depends(require_staff), db: Session = Depends(get_db)):
    return _get_macro(db, macro_id)


@router.post("", response_model=MacroOut, status_code=status.HTTP_201_CREATED)
def create_macro(
    payload: MacroCreate, admin: User = Depends(require_admin), db: Session = Depends(get_db)
):
    tags = [t.name for t in resolve_tags(db, payload.add_tags)]
    macro = Macro(
        **payload.model_dump(exclude={"add_tags", "title"}),
        title=payload.title.strip(),
        add_tags=tags,
        created_by_id=admin.id,
    )
    db.add(macro)
    try:
        record(db, "macro.created", macro, actor=admin, details={"title": macro.title})
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status.HTTP_409_CONFLICT, detail="A macro with this title already exists"
        ) from None
    _commit_or_conflict(db)
    db.refresh(macro)
    return macro


@router.patch("/{macro_id}", response_model=MacroOut)
def update_macro(
    macro_id: int,
    payload: MacroUpdate,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    macro = _get_macro(db, macro_id)
    changes = payload.model_dump(exclude_unset=True)
    if changes.get("add_tags") is not None:
        changes["add_tags"] = [t.name for t in resolve_tags(db, changes["add_tags"])]
    if changes.get("title") is not None:
        changes["title"] = changes["title"].strip()
    for name, value in changes.items():
        if value is None and name in ("title", "comment_is_internal", "add_tags", "is_active"):
            continue
        setattr(macro, name, value)
    if not (macro.comment_body or macro.set_status or macro.set_priority or macro.add_tags):
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY, detail="A macro needs at least one action"
        )
    record(db, "macro.updated", macro, actor=admin, details={"fields": sorted(changes)})
    _commit_or_conflict(db)
    db.refresh(macro)
    return macro


@router.delete("/{macro_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_macro(
    macro_id: int, admin: User = Depends(require_admin), db: Session = Depends(get_db)
):
    macro = _get_macro(db, macro_id)
    record(db, "macro.deleted", macro, actor=admin, details={"title": macro.title})
    db.delete(macro)
    db.commit()
