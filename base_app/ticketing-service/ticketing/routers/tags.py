from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ticketing.audit import record
from ticketing.auth import require_admin, require_staff
from ticketing.db import get_db
from ticketing.models import Tag, User
from ticketing.schemas import TagCreate, TagOut

router = APIRouter(prefix="/tags", tags=["tags"])


@router.get("", response_model=list[TagOut])
def list_tags(_: User = Depends(require_staff), db: Session = Depends(get_db)):
    return db.scalars(select(Tag).order_by(Tag.name)).all()


@router.post("", response_model=TagOut, status_code=status.HTTP_201_CREATED)
def create_tag(
    payload: TagCreate, admin: User = Depends(require_admin), db: Session = Depends(get_db)
):
    tag = Tag(name=payload.name)
    db.add(tag)
    try:
        record(db, "tag.created", tag, actor=admin, details={"name": tag.name})
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status.HTTP_409_CONFLICT, detail="Tag already exists") from None
    db.refresh(tag)
    return tag


@router.delete("/{tag_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_tag(tag_id: int, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    tag = db.get(Tag, tag_id)
    if tag is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Not found")
    record(db, "tag.deleted", tag, actor=admin, details={"name": tag.name})
    db.delete(tag)
    db.commit()
