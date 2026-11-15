from datetime import datetime, timezone

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from ticketing.audit import diff, record, snapshot
from ticketing.auth import get_current_user, require_staff
from ticketing.db import get_db
from ticketing.models import (
    AuditEvent,
    Comment,
    Organization,
    Role,
    Tag,
    Ticket,
    TicketPriority,
    TicketStatus,
    User,
    ticket_tags,
)
from ticketing.permissions import is_staff, load_ticket
from ticketing.schemas import (
    AuditEventOut,
    CommentCreate,
    CommentOut,
    TicketCreate,
    TicketOut,
    TicketPage,
    TicketTagsUpdate,
    TicketUpdate,
)
from ticketing.sla import apply_targets, mark_first_response, overdue_clause, sync_resolution

router = APIRouter(prefix="/tickets", tags=["tickets"])

STAFF_TRANSITIONS = {
    TicketStatus.OPEN: {TicketStatus.PENDING, TicketStatus.RESOLVED, TicketStatus.CLOSED},
    TicketStatus.PENDING: {TicketStatus.OPEN, TicketStatus.RESOLVED, TicketStatus.CLOSED},
    TicketStatus.RESOLVED: {TicketStatus.OPEN, TicketStatus.CLOSED},
    TicketStatus.CLOSED: {TicketStatus.OPEN},
}


TRACKED_FIELDS = ("status", "priority", "assignee_id", "subject")


def _touch(ticket: Ticket) -> None:
    ticket.updated_at = datetime.now(timezone.utc)


@router.post("", response_model=TicketOut, status_code=status.HTTP_201_CREATED)
def create_ticket(
    payload: TicketCreate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    if is_staff(user):
        if payload.organization_id is None or payload.requester_id is None:
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_ENTITY,
                detail="organization_id and requester_id are required for staff",
            )
        requester = db.get(User, payload.requester_id)
        if (
            db.get(Organization, payload.organization_id) is None
            or requester is None
            or requester.role != Role.CUSTOMER
            or requester.organization_id != payload.organization_id
        ):
            raise HTTPException(
                status.HTTP_422_UNPROCESSABLE_ENTITY, detail="Unknown requester or organization"
            )
        organization_id, requester_id = payload.organization_id, requester.id
    else:
        foreign_org = payload.organization_id not in (None, user.organization_id)
        foreign_requester = payload.requester_id not in (None, user.id)
        if foreign_org or foreign_requester:
            raise HTTPException(status.HTTP_403_FORBIDDEN, detail="Forbidden")
        organization_id, requester_id = user.organization_id, user.id

    now = datetime.now(timezone.utc)
    ticket = Ticket(
        organization_id=organization_id,
        requester_id=requester_id,
        subject=payload.subject.strip(),
        body=payload.body,
        priority=payload.priority,
        created_at=now,
        updated_at=now,
    )
    apply_targets(db, ticket)
    db.add(ticket)
    record(db, "ticket.created", ticket, actor=user, details={"priority": ticket.priority.value})
    db.commit()
    db.refresh(ticket)
    return ticket


@router.get("", response_model=TicketPage)
def list_tickets(
    status_: TicketStatus | None = Query(default=None, alias="status"),
    priority: TicketPriority | None = None,
    assignee_id: int | None = None,
    organization_id: int | None = None,
    tag: str | None = None,
    overdue: bool | None = None,
    limit: int = Query(default=25, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    stmt = select(Ticket)
    if not is_staff(user):
        stmt = stmt.where(Ticket.organization_id == user.organization_id)
    elif organization_id is not None:
        stmt = stmt.where(Ticket.organization_id == organization_id)
    if status_ is not None:
        stmt = stmt.where(Ticket.status == status_)
    if priority is not None:
        stmt = stmt.where(Ticket.priority == priority)
    if assignee_id is not None:
        stmt = stmt.where(Ticket.assignee_id == assignee_id)
    if tag is not None:
        stmt = (
            stmt.join(ticket_tags, ticket_tags.c.ticket_id == Ticket.id)
            .join(Tag, Tag.id == ticket_tags.c.tag_id)
            .where(Tag.name == tag)
        )
    if overdue is not None:
        clause = overdue_clause(datetime.now(timezone.utc))
        stmt = stmt.where(clause if overdue else ~clause)

    total = db.scalar(select(func.count()).select_from(stmt.subquery()))
    items = db.scalars(
        stmt.order_by(Ticket.created_at.desc(), Ticket.id.desc()).limit(limit).offset(offset)
    ).all()
    return TicketPage(items=items, total=total, limit=limit, offset=offset)


@router.get("/{ticket_id}", response_model=TicketOut)
def get_ticket(
    ticket_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)
):
    return load_ticket(db, ticket_id, user)


@router.patch("/{ticket_id}", response_model=TicketOut)
def update_ticket(
    ticket_id: int,
    payload: TicketUpdate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    ticket = load_ticket(db, ticket_id, user)
    changes = payload.model_dump(exclude_unset=True)
    before = snapshot(ticket, *TRACKED_FIELDS)

    if not is_staff(user):
        if set(changes) != {"status"} or changes["status"] != TicketStatus.CLOSED:
            raise HTTPException(
                status.HTTP_403_FORBIDDEN, detail="Customers can only close tickets"
            )
        if ticket.status == TicketStatus.CLOSED:
            raise HTTPException(status.HTTP_409_CONFLICT, detail="Ticket is already closed")
        ticket.status = TicketStatus.CLOSED
        sync_resolution(ticket, datetime.now(timezone.utc))
        _touch(ticket)
        record(
            db,
            "ticket.updated",
            ticket,
            actor=user,
            details=diff(before, snapshot(ticket, "status")),
        )
        db.commit()
        return ticket

    if "status" in changes and changes["status"] != ticket.status:
        target = changes["status"]
        if target not in STAFF_TRANSITIONS[ticket.status]:
            raise HTTPException(
                status.HTTP_409_CONFLICT,
                detail=f"Cannot move ticket from {ticket.status.value} to {target.value}",
            )
        ticket.status = changes["status"]
    if "assignee_id" in changes:
        assignee_id = changes["assignee_id"]
        if assignee_id is not None:
            assignee = db.get(User, assignee_id)
            if assignee is None or not assignee.is_active or not is_staff(assignee):
                raise HTTPException(
                    status.HTTP_422_UNPROCESSABLE_ENTITY,
                    detail="Tickets can only be assigned to active staff",
                )
        ticket.assignee_id = assignee_id
    if changes.get("subject") is not None:
        ticket.subject = changes["subject"].strip()
    if changes.get("priority") is not None and changes["priority"] != ticket.priority:
        ticket.priority = changes["priority"]
        apply_targets(db, ticket)

    delta = diff(before, snapshot(ticket, *TRACKED_FIELDS))
    if delta:
        sync_resolution(ticket, datetime.now(timezone.utc))
        _touch(ticket)
        record(db, "ticket.updated", ticket, actor=user, details=delta)
    db.commit()
    db.refresh(ticket)
    return ticket


@router.put("/{ticket_id}/tags", response_model=TicketOut)
def set_ticket_tags(
    ticket_id: int,
    payload: TicketTagsUpdate,
    user: User = Depends(require_staff),
    db: Session = Depends(get_db),
):
    ticket = load_ticket(db, ticket_id, user)
    names = sorted(set(payload.names))
    tags = db.scalars(select(Tag).where(Tag.name.in_(names))).all()
    missing = set(names) - {t.name for t in tags}
    if missing:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Unknown tags: {', '.join(sorted(missing))}",
        )
    previous = [t.name for t in ticket.tags]
    ticket.tags = list(tags)
    if previous != names:
        _touch(ticket)
        record(db, "ticket.tags_changed", ticket, actor=user, details={"tags": [previous, names]})
    db.commit()
    db.refresh(ticket)
    return ticket


@router.get("/{ticket_id}/history", response_model=list[AuditEventOut])
def ticket_history(
    ticket_id: int, user: User = Depends(require_staff), db: Session = Depends(get_db)
):
    ticket = load_ticket(db, ticket_id, user)
    return db.scalars(
        select(AuditEvent)
        .where(AuditEvent.entity_type == "ticket", AuditEvent.entity_id == ticket.id)
        .order_by(AuditEvent.id)
    ).all()


@router.get("/{ticket_id}/comments", response_model=list[CommentOut])
def list_comments(
    ticket_id: int, user: User = Depends(get_current_user), db: Session = Depends(get_db)
):
    ticket = load_ticket(db, ticket_id, user)
    stmt = select(Comment).where(Comment.ticket_id == ticket.id).order_by(Comment.id)
    if not is_staff(user):
        stmt = stmt.where(Comment.is_internal.is_(False))
    return db.scalars(stmt).all()


@router.post(
    "/{ticket_id}/comments", response_model=CommentOut, status_code=status.HTTP_201_CREATED
)
def add_comment(
    ticket_id: int,
    payload: CommentCreate,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
):
    ticket = load_ticket(db, ticket_id, user)
    staff = is_staff(user)
    if payload.is_internal and not staff:
        raise HTTPException(status.HTTP_403_FORBIDDEN, detail="Only staff can add internal notes")
    if ticket.status == TicketStatus.CLOSED:
        raise HTTPException(status.HTTP_409_CONFLICT, detail="Ticket is closed")

    comment = Comment(
        ticket_id=ticket.id, author_id=user.id, body=payload.body, is_internal=payload.is_internal
    )
    db.add(comment)
    record(db, "comment.created", comment, actor=user, details={"ticket_id": ticket.id})
    previous_status = ticket.status
    now = datetime.now(timezone.utc)
    if not payload.is_internal:
        if staff:
            mark_first_response(ticket, now)
        if staff and ticket.status == TicketStatus.OPEN:
            ticket.status = TicketStatus.PENDING
        elif not staff and ticket.status in (TicketStatus.PENDING, TicketStatus.RESOLVED):
            ticket.status = TicketStatus.OPEN
    if ticket.status != previous_status:
        sync_resolution(ticket, now)
        record(
            db,
            "ticket.updated",
            ticket,
            actor=user,
            details={"status": [previous_status.value, ticket.status.value]},
        )
    _touch(ticket)
    db.commit()
    db.refresh(comment)
    return comment
