from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from ticketing.audit import diff, record, snapshot
from ticketing.auth import require_admin, require_staff
from ticketing.db import get_db
from ticketing.models import SlaPolicy, TicketPriority, User
from ticketing.schemas import SlaPolicyOut, SlaPolicyUpdate

router = APIRouter(prefix="/sla-policies", tags=["sla"])

FIELDS = ("first_response_minutes", "resolution_minutes")


@router.get("", response_model=list[SlaPolicyOut])
def list_policies(_: User = Depends(require_staff), db: Session = Depends(get_db)):
    policies = db.scalars(select(SlaPolicy)).all()
    order = list(TicketPriority)
    return sorted(policies, key=lambda p: order.index(p.priority))


@router.put("/{priority}", response_model=SlaPolicyOut)
def update_policy(
    priority: TicketPriority,
    payload: SlaPolicyUpdate,
    admin: User = Depends(require_admin),
    db: Session = Depends(get_db),
):
    policy = db.scalar(select(SlaPolicy).where(SlaPolicy.priority == priority))
    if policy is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, detail="Not found")

    before = snapshot(policy, *FIELDS)
    policy.first_response_minutes = payload.first_response_minutes
    policy.resolution_minutes = payload.resolution_minutes
    changes = diff(before, snapshot(policy, *FIELDS))
    if changes:
        record(
            db,
            "sla_policy.updated",
            policy,
            actor=admin,
            details={"priority": priority.value, **changes},
        )
    db.commit()
    db.refresh(policy)
    return policy
