"""Who gets notified about what.

Rows land in the ``notifications`` table; ``ticketing.worker`` delivers them.
"""

from sqlalchemy import select
from sqlalchemy.orm import Session

from ticketing.models import Comment, Notification, Ticket, TicketStatus, TicketWatcher, User
from ticketing.permissions import is_staff


def _subject(ticket: Ticket) -> str:
    return f"[#{ticket.id}] {ticket.subject}"


def _watchers(db: Session, ticket: Ticket, actor: User, *, staff_only: bool = False) -> list[User]:
    users = db.scalars(
        select(User)
        .join(TicketWatcher, TicketWatcher.user_id == User.id)
        .where(TicketWatcher.ticket_id == ticket.id, User.is_active.is_(True), User.id != actor.id)
        .order_by(User.id)
    ).all()
    return [u for u in users if is_staff(u) or not staff_only]


def enqueue(db: Session, recipient: User, ticket: Ticket, kind: str, body: str) -> Notification:
    notification = Notification(
        recipient_id=recipient.id,
        ticket_id=ticket.id,
        kind=kind,
        subject=_subject(ticket),
        body=body,
    )
    db.add(notification)
    return notification


def notify_ticket_received(db: Session, ticket: Ticket) -> None:
    requester = db.get(User, ticket.requester_id)
    if requester is not None and requester.is_active:
        enqueue(
            db,
            requester,
            ticket,
            "ticket_received",
            f"Hi {requester.display_name},\n\n"
            f"We have received your request #{ticket.id} and will get back to you soon.",
        )


def notify_comment(db: Session, ticket: Ticket, comment: Comment, author: User) -> None:
    """Public replies go to every watcher; internal notes only to staff."""
    if comment.is_internal:
        kind, body = "internal_note", f"{author.display_name} added an internal note:\n\n"
    else:
        kind, body = "reply", f"{author.display_name} replied:\n\n"
    for recipient in _watchers(db, ticket, author, staff_only=comment.is_internal):
        enqueue(db, recipient, ticket, kind, body + comment.body)


def notify_assigned(db: Session, ticket: Ticket, assignee: User, actor: User) -> None:
    if assignee.id != actor.id and assignee.is_active:
        enqueue(
            db,
            assignee,
            ticket,
            "assigned",
            f"{actor.display_name} assigned ticket #{ticket.id} to you.",
        )


def notify_status_change(db: Session, ticket: Ticket, actor: User, previous: TicketStatus) -> None:
    if ticket.status == previous:
        return
    body = (
        f"{actor.display_name} changed the status of #{ticket.id} "
        f"from {previous.value} to {ticket.status.value}."
    )
    # The actor already knows, everyone else watching hears about it.
    for recipient in _watchers(db, ticket, actor):
        enqueue(db, recipient, ticket, "status_changed", body)
