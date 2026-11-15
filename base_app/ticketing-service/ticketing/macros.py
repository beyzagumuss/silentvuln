"""Applying macros (canned responses) to tickets."""

from fastapi import HTTPException, status
from sqlalchemy.orm import Session

from ticketing.audit import diff, record, snapshot
from ticketing.models import Comment, Macro, Ticket, TicketStatus, User
from ticketing.notifications import notify_status_change
from ticketing.templating import render
from ticketing.ticket_ops import (
    TRACKED_FIELDS,
    change_priority,
    move_status,
    post_comment,
    resolve_tags,
    touch,
)


def placeholder_values(ticket: Ticket, agent: User) -> dict[str, str]:
    return {
        "ticket.id": str(ticket.id),
        "ticket.subject": ticket.subject,
        "requester.name": ticket.requester.display_name,
        "organization.name": ticket.organization.name,
        "agent.name": agent.display_name,
    }


def apply_macro(db: Session, ticket: Ticket, macro: Macro, agent: User) -> Comment | None:
    """Run the macro's actions: comment, status, priority, tags.

    An explicit status on the macro wins over the pending transition caused by the reply.
    """
    if ticket.status == TicketStatus.CLOSED:
        raise HTTPException(status.HTTP_409_CONFLICT, detail="Ticket is closed")

    before = snapshot(ticket, *TRACKED_FIELDS)
    tags_before = [t.name for t in ticket.tags]
    extra_tags = resolve_tags(db, macro.add_tags) if macro.add_tags else []

    comment = None
    if macro.comment_body:
        body = render(macro.comment_body, placeholder_values(ticket, agent))
        comment = post_comment(db, ticket, agent, body, is_internal=macro.comment_is_internal)
    if macro.set_status is not None:
        status_before = ticket.status
        move_status(ticket, macro.set_status)
        notify_status_change(db, ticket, agent, status_before)
    if macro.set_priority is not None:
        change_priority(db, ticket, macro.set_priority)
    if extra_tags:
        current = {t.name: t for t in ticket.tags}
        current.update({t.name: t for t in extra_tags})
        ticket.tags = [current[name] for name in sorted(current)]

    changes = diff(before, snapshot(ticket, *TRACKED_FIELDS))
    tags_after = [t.name for t in ticket.tags]
    if tags_after != tags_before:
        changes["tags"] = [tags_before, tags_after]

    # FIXME: read-modify-write, two agents applying the same macro at once can lose a count.
    macro.usage_count += 1
    touch(ticket)
    record(
        db,
        "macro.applied",
        ticket,
        actor=agent,
        details={"macro_id": macro.id, "title": macro.title, "changes": changes},
    )
    return comment
