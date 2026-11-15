from datetime import datetime, timedelta

from sqlalchemy import and_, or_, select
from sqlalchemy.orm import Session
from sqlalchemy.sql.elements import ColumnElement

from ticketing.models import SlaPolicy, Ticket, TicketPriority, TicketStatus, as_utc

DEFAULT_TARGETS = {
    TicketPriority.URGENT: (60, 4 * 60),
    TicketPriority.HIGH: (4 * 60, 24 * 60),
    TicketPriority.NORMAL: (8 * 60, 3 * 24 * 60),
    TicketPriority.LOW: (24 * 60, 5 * 24 * 60),
}

ACTIVE_STATUSES = (TicketStatus.OPEN, TicketStatus.PENDING)
DONE_STATUSES = (TicketStatus.RESOLVED, TicketStatus.CLOSED)


def ensure_default_policies(db: Session) -> None:
    existing = set(db.scalars(select(SlaPolicy.priority)))
    for priority, (first_response, resolution) in DEFAULT_TARGETS.items():
        if priority not in existing:
            db.add(
                SlaPolicy(
                    priority=priority,
                    first_response_minutes=first_response,
                    resolution_minutes=resolution,
                )
            )


def apply_targets(db: Session, ticket: Ticket) -> None:
    policy = db.scalar(select(SlaPolicy).where(SlaPolicy.priority == ticket.priority))
    if policy is None:
        ticket.first_response_due_at = None
        ticket.resolution_due_at = None
        return
    opened = as_utc(ticket.created_at)
    ticket.first_response_due_at = opened + timedelta(minutes=policy.first_response_minutes)
    ticket.resolution_due_at = opened + timedelta(minutes=policy.resolution_minutes)


def sync_resolution(ticket: Ticket, now: datetime) -> None:
    if ticket.status in DONE_STATUSES:
        if ticket.resolved_at is None:
            ticket.resolved_at = now
    else:
        ticket.resolved_at = None


def mark_first_response(ticket: Ticket, now: datetime) -> None:
    if ticket.first_responded_at is None:
        ticket.first_responded_at = now


def overdue_clause(now: datetime) -> ColumnElement[bool]:
    missed_response = and_(
        Ticket.first_responded_at.is_(None),
        Ticket.first_response_due_at.is_not(None),
        Ticket.first_response_due_at < now,
    )
    missed_resolution = and_(
        Ticket.resolution_due_at.is_not(None),
        Ticket.resolution_due_at < now,
    )
    return and_(Ticket.status.in_(ACTIVE_STATUSES), or_(missed_response, missed_resolution))
