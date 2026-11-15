"""Fill an empty local database with a few organizations, users and tickets.

    alembic upgrade head
    python scripts/seed_dev_data.py

Every seeded account gets the password you type at the prompt. Refuses to run against a
database that already has organizations in it.
"""

import getpass
import sys
from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select
from sqlalchemy.orm import Session, sessionmaker

from ticketing.config import get_settings
from ticketing.db import make_engine
from ticketing.models import (
    Organization,
    Role,
    Tag,
    Ticket,
    TicketPriority,
    TicketStatus,
    User,
)
from ticketing.schemas import MIN_PASSWORD_LENGTH
from ticketing.security import hash_password
from ticketing.sla import apply_targets, sync_resolution
from ticketing.ticket_ops import add_watcher, post_comment

ORGANIZATIONS = [
    ("Northwind Freight", "business"),
    ("Brightline Dental", "basic"),
    ("Kestrel Analytics", "enterprise"),
]

STAFF = [
    ("admin@halvorsen.example", "Desk Admin", Role.ADMIN),
    ("mira@halvorsen.example", "Mira Holt", Role.AGENT),
    ("tomas@halvorsen.example", "Tomas Berg", Role.AGENT),
]

CUSTOMERS = [
    ("ops@northwind.example", "Lena Fischer", "Northwind Freight"),
    ("it@northwind.example", "Sam Okafor", "Northwind Freight"),
    ("frontdesk@brightline.example", "Ana Ribeiro", "Brightline Dental"),
    ("data@kestrel.example", "Yuki Tanaka", "Kestrel Analytics"),
]

TAGS = ["billing", "bug", "feature-request", "integration", "onboarding", "vip"]

# (requester email, subject, priority, status, hours ago, tags, assignee email)
TICKETS = [
    (
        "ops@northwind.example",
        "Invoice for August shows wrong VAT",
        TicketPriority.HIGH,
        TicketStatus.OPEN,
        3,
        ["billing"],
        "mira@halvorsen.example",
    ),
    (
        "ops@northwind.example",
        "Add a second billing contact",
        TicketPriority.LOW,
        TicketStatus.RESOLVED,
        70,
        ["billing"],
        "mira@halvorsen.example",
    ),
    (
        "it@northwind.example",
        "Search is slow for large date ranges",
        TicketPriority.NORMAL,
        TicketStatus.PENDING,
        26,
        ["bug"],
        "tomas@halvorsen.example",
    ),
    (
        "it@northwind.example",
        "Shipment status sync stopped yesterday",
        TicketPriority.URGENT,
        TicketStatus.OPEN,
        1,
        ["integration", "vip"],
        None,
    ),
    (
        "frontdesk@brightline.example",
        "How do I invite a colleague?",
        TicketPriority.NORMAL,
        TicketStatus.CLOSED,
        120,
        ["onboarding"],
        "mira@halvorsen.example",
    ),
    (
        "frontdesk@brightline.example",
        "Reminder emails go out twice",
        TicketPriority.HIGH,
        TicketStatus.OPEN,
        9,
        ["bug"],
        None,
    ),
    (
        "data@kestrel.example",
        "Dark mode for the dashboard",
        TicketPriority.LOW,
        TicketStatus.OPEN,
        200,
        ["feature-request"],
        None,
    ),
    (
        "data@kestrel.example",
        "Scheduled report arrives empty on Mondays",
        TicketPriority.URGENT,
        TicketStatus.PENDING,
        5,
        ["vip"],
        "tomas@halvorsen.example",
    ),
]


def seed(db: Session, password_hash: str) -> None:
    now = datetime.now(timezone.utc)
    orgs = {name: Organization(name=name, plan=plan) for name, plan in ORGANIZATIONS}
    db.add_all(orgs.values())

    users: dict[str, User] = {}
    for email, name, role in STAFF:
        users[email] = User(email=email, display_name=name, role=role, password_hash=password_hash)
    for email, name, org in CUSTOMERS:
        users[email] = User(
            email=email,
            display_name=name,
            role=Role.CUSTOMER,
            organization=orgs[org],
            password_hash=password_hash,
        )
    db.add_all(users.values())

    tags = {name: Tag(name=name) for name in TAGS}
    db.add_all(tags.values())
    db.flush()

    for email, subject, priority, final_status, hours_ago, tag_names, assignee in TICKETS:
        requester = users[email]
        opened = now - timedelta(hours=hours_ago)
        ticket = Ticket(
            organization_id=requester.organization_id,
            requester_id=requester.id,
            subject=subject,
            body=f"{subject}.\n\nSeeded for local development.",
            priority=priority,
            created_at=opened,
            updated_at=opened,
            tags=[tags[name] for name in tag_names],
        )
        apply_targets(db, ticket)
        db.add(ticket)
        db.flush()
        add_watcher(db, ticket, requester)
        if assignee:
            ticket.assignee_id = users[assignee].id
            add_watcher(db, ticket, users[assignee])
            reply = post_comment(
                db, ticket, users[assignee], "Thanks, looking into it.", is_internal=False
            )
            reply.created_at = ticket.first_responded_at = opened + timedelta(minutes=20)
        if final_status != ticket.status:
            ticket.status = final_status
            sync_resolution(ticket, now)


def main() -> int:
    settings = get_settings()
    factory = sessionmaker(bind=make_engine(settings.database_url))
    with factory() as db:
        if db.scalar(select(func.count()).select_from(Organization)):
            print("Database already has data, not seeding.", file=sys.stderr)
            return 1
        password = getpass.getpass("Password for all seeded accounts: ")
        if len(password) < MIN_PASSWORD_LENGTH:
            print(f"Password must be at least {MIN_PASSWORD_LENGTH} characters", file=sys.stderr)
            return 1
        seed(db, hash_password(password, iterations=settings.password_hash_iterations))
        db.commit()
    print(f"Seeded {len(ORGANIZATIONS)} organizations, {len(TICKETS)} tickets.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
