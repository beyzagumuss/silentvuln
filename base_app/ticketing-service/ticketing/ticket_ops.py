"""Ticket state changes shared by the REST handlers and macros."""

from datetime import datetime, timezone

from fastapi import HTTPException, status
from sqlalchemy import select
from sqlalchemy.orm import Session

from ticketing.audit import record
from ticketing.models import (
    Comment,
    Role,
    Tag,
    Ticket,
    TicketPriority,
    TicketStatus,
    TicketWatcher,
    User,
)
from ticketing.notifications import notify_comment
from ticketing.permissions import is_staff
from ticketing.sla import apply_targets, mark_first_response, sync_resolution

STAFF_TRANSITIONS = {
    TicketStatus.OPEN: {TicketStatus.PENDING, TicketStatus.RESOLVED, TicketStatus.CLOSED},
    TicketStatus.PENDING: {TicketStatus.OPEN, TicketStatus.RESOLVED, TicketStatus.CLOSED},
    TicketStatus.RESOLVED: {TicketStatus.OPEN, TicketStatus.CLOSED},
    TicketStatus.CLOSED: {TicketStatus.OPEN},
}

TRACKED_FIELDS = ("status", "priority", "assignee_id", "subject")


def touch(ticket: Ticket) -> None:
    ticket.updated_at = datetime.now(timezone.utc)


def move_status(ticket: Ticket, target: TicketStatus) -> None:
    """Validate and apply a status change using the staff transition rules."""
    if target == ticket.status:
        return
    if target not in STAFF_TRANSITIONS[ticket.status]:
        raise HTTPException(
            status.HTTP_409_CONFLICT,
            detail=f"Cannot move ticket from {ticket.status.value} to {target.value}",
        )
    ticket.status = target
    sync_resolution(ticket, datetime.now(timezone.utc))


def change_priority(db: Session, ticket: Ticket, priority: TicketPriority) -> None:
    if priority != ticket.priority:
        ticket.priority = priority
        apply_targets(db, ticket)


def resolve_tags(db: Session, names: list[str]) -> list[Tag]:
    wanted = sorted(set(names))
    tags = db.scalars(select(Tag).where(Tag.name.in_(wanted)).order_by(Tag.name)).all()
    missing = set(wanted) - {t.name for t in tags}
    if missing:
        raise HTTPException(
            status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail=f"Unknown tags: {', '.join(sorted(missing))}",
        )
    return list(tags)


def add_watcher(db: Session, ticket: Ticket, user: User) -> bool:
    if db.get(TicketWatcher, (ticket.id, user.id)) is not None:
        return False
    db.add(TicketWatcher(ticket_id=ticket.id, user_id=user.id))
    db.flush()
    return True


def can_watch(ticket: Ticket, user: User) -> bool:
    if not user.is_active:
        return False
    if is_staff(user):
        return True
    return user.role == Role.CUSTOMER and user.organization_id == ticket.organization_id


def post_comment(
    db: Session, ticket: Ticket, author: User, body: str, *, is_internal: bool
) -> Comment:
    """Add a comment and apply the usual side effects.

    - staff replies count as the first response and move open tickets to pending
    - customer replies reopen pending/resolved tickets
    - watchers get notified
    """
    if ticket.status == TicketStatus.CLOSED:
        raise HTTPException(status.HTTP_409_CONFLICT, detail="Ticket is closed")

    staff = is_staff(author)
    comment = Comment(ticket_id=ticket.id, author_id=author.id, body=body, is_internal=is_internal)
    db.add(comment)
    record(db, "comment.created", comment, actor=author, details={"ticket_id": ticket.id})
    if staff:
        add_watcher(db, ticket, author)

    previous_status = ticket.status
    now = datetime.now(timezone.utc)
    if not is_internal:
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
            actor=author,
            details={"status": [previous_status.value, ticket.status.value]},
        )
    touch(ticket)
    db.flush()
    notify_comment(db, ticket, comment, author)
    return comment
