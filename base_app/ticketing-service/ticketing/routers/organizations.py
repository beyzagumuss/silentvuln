from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from ticketing.audit import record
from ticketing.auth import get_current_user, require_admin, require_staff
from ticketing.db import get_db
from ticketing.models import Organization, User
from ticketing.permissions import ensure_organization_access
from ticketing.schemas import OrganizationCreate, OrganizationOut

router = APIRouter(prefix="/organizations", tags=["organizations"])


@router.post("", response_model=OrganizationOut, status_code=status.HTTP_201_CREATED)
def create_organization(
    payload: OrganizationCreate,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    org = Organization(name=payload.name.strip(), plan=payload.plan)
    db.add(org)
    try:
        record(db, "organization.created", org, actor=admin, details={"plan": org.plan})
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(
            status.HTTP_409_CONFLICT, detail="Organization already exists"
        ) from None
    db.refresh(org)
    return org


@router.get("", response_model=list[OrganizationOut])
def list_organizations(_: User = Depends(require_staff), db: Session = Depends(get_db)):
    return db.scalars(select(Organization).order_by(Organization.name)).all()


@router.get("/{organization_id}", response_model=OrganizationOut)
def get_organization(
    organization_id: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    ensure_organization_access(user, organization_id)
    org = db.get(Organization, organization_id)
    if org is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Not found")
    return org
