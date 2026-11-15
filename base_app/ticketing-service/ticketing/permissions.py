"""Tenant scoping helpers. Customers only ever see their own organization's data."""

from fastapi import HTTPException, status
from sqlalchemy.orm import Session

from ticketing.models import Role, Ticket, User


def is_staff(user: User) -> bool:
    return user.role in (Role.AGENT, Role.ADMIN)


def can_access_organization(user: User, organization_id: int) -> bool:
    return is_staff(user) or user.organization_id == organization_id


def ensure_organization_access(user: User, organization_id: int) -> None:
    if not can_access_organization(user, organization_id):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not found")


def load_ticket(db: Session, ticket_id: int, user: User) -> Ticket:
    """Fetch a ticket the user is allowed to see.

    Other tenants' tickets give 404 rather than 403 so ids don't leak.
    """
    ticket = db.get(Ticket, ticket_id)
    if ticket is None or not can_access_organization(user, ticket.organization_id):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Ticket not found")
    return ticket
