"""Audit trail helpers.

Events are added to the caller's session, so they commit (or roll back) together
with the change they describe.
"""

import enum
import re
from datetime import datetime
from typing import Any

from sqlalchemy.orm import Session

from ticketing.db import Base
from ticketing.models import AuditEvent, Comment, Organization, User
from ticketing.observability import current_request_id


def _jsonable(value: Any) -> Any:
    if isinstance(value, enum.Enum):
        return value.value
    if isinstance(value, datetime):
        return value.isoformat()
    return value


def snapshot(obj: Base, *fields: str) -> dict[str, Any]:
    return {name: _jsonable(getattr(obj, name)) for name in fields}


def diff(before: dict[str, Any], after: dict[str, Any]) -> dict[str, list[Any]]:
    """``{field: [old, new]}`` for the fields that changed."""
    return {
        name: [before.get(name), value]
        for name, value in after.items()
        if before.get(name) != value
    }


def _entity_type(entity: Base) -> str:
    return re.sub(r"(?<!^)(?=[A-Z])", "_", type(entity).__name__).lower()


def _organization_of(entity: Base) -> int | None:
    if isinstance(entity, Organization):
        return entity.id
    if isinstance(entity, Comment):
        return entity.ticket.organization_id
    return getattr(entity, "organization_id", None)


def record(
    db: Session,
    action: str,
    entity: Base,
    *,
    actor: User | None,
    details: dict[str, Any] | None = None,
) -> AuditEvent:
    """Stage an audit event for ``entity``. Flushes first if the entity has no id yet."""
    if getattr(entity, "id", None) is None:
        db.flush()
    event = AuditEvent(
        action=action,
        entity_type=_entity_type(entity),
        entity_id=entity.id,
        actor_id=actor.id if actor else None,
        organization_id=_organization_of(entity),
        details=details or None,
        request_id=current_request_id(),
    )
    db.add(event)
    return event
