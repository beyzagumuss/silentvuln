from fastapi import HTTPException, status

from ticketing.models import Role, User


def is_staff(user: User) -> bool:
    return user.role in (Role.AGENT, Role.ADMIN)


def can_access_organization(user: User, organization_id: int) -> bool:
    return is_staff(user) or user.organization_id == organization_id


def ensure_organization_access(user: User, organization_id: int) -> None:
    if not can_access_organization(user, organization_id):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Not found")
