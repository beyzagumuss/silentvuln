from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from ticketing.models import Role, TicketPriority, TicketStatus

MIN_PASSWORD_LENGTH = 12


def _normalize_email(value: str) -> str:
    value = value.strip().lower()
    local, sep, domain = value.partition("@")
    if not sep or not local or "." not in domain:
        raise ValueError("invalid email address")
    return value


class LoginRequest(BaseModel):
    email: str
    password: str

    _normalize = field_validator("email")(_normalize_email)


class TokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    expires_at: datetime


class PasswordChange(BaseModel):
    current_password: str
    new_password: str = Field(min_length=MIN_PASSWORD_LENGTH, max_length=256)


class OrganizationCreate(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    plan: str = Field(default="basic", pattern="^(basic|business|enterprise)$")


class OrganizationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    plan: str
    created_at: datetime


class UserCreate(BaseModel):
    email: str
    display_name: str = Field(min_length=1, max_length=120)
    role: Role
    organization_id: int | None = None
    password: str = Field(min_length=MIN_PASSWORD_LENGTH, max_length=256)

    _normalize = field_validator("email")(_normalize_email)

    @model_validator(mode="after")
    def _check_organization(self) -> "UserCreate":
        if self.role == Role.CUSTOMER and self.organization_id is None:
            raise ValueError("customers must belong to an organization")
        if self.role != Role.CUSTOMER and self.organization_id is not None:
            raise ValueError("staff accounts cannot belong to a customer organization")
        return self


class UserUpdate(BaseModel):
    display_name: str | None = Field(default=None, min_length=1, max_length=120)
    is_active: bool | None = None


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    email: str
    display_name: str
    role: Role
    organization_id: int | None
    is_active: bool
    created_at: datetime
    last_login_at: datetime | None


TAG_PATTERN = "^[a-z0-9][a-z0-9-]{0,39}$"


class TagCreate(BaseModel):
    name: str = Field(pattern=TAG_PATTERN)


class TagOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str


class TicketCreate(BaseModel):
    subject: str = Field(min_length=1, max_length=200)
    body: str = Field(min_length=1, max_length=20_000)
    priority: TicketPriority = TicketPriority.NORMAL
    organization_id: int | None = None
    requester_id: int | None = None


class TicketUpdate(BaseModel):
    subject: str | None = Field(default=None, min_length=1, max_length=200)
    status: TicketStatus | None = None
    priority: TicketPriority | None = None
    assignee_id: int | None = None


class TicketOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    organization_id: int
    requester_id: int
    assignee_id: int | None
    subject: str
    body: str
    status: TicketStatus
    priority: TicketPriority
    tags: list[str]
    created_at: datetime
    updated_at: datetime
    first_response_due_at: datetime | None
    resolution_due_at: datetime | None
    first_responded_at: datetime | None
    resolved_at: datetime | None

    @field_validator("tags", mode="before")
    @classmethod
    def _tag_names(cls, value):
        return [getattr(tag, "name", tag) for tag in value]


class TicketPage(BaseModel):
    items: list[TicketOut]
    total: int
    limit: int
    offset: int


class TicketTagsUpdate(BaseModel):
    names: list[str] = Field(max_length=20)


class CommentCreate(BaseModel):
    body: str = Field(min_length=1, max_length=20_000)
    is_internal: bool = False


class CommentOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    ticket_id: int
    author_id: int
    body: str
    is_internal: bool
    created_at: datetime


class AuditEventOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    action: str
    entity_type: str
    entity_id: int | None
    actor_id: int | None
    organization_id: int | None
    details: dict[str, Any] | None
    created_at: datetime


class AuditEventPage(BaseModel):
    items: list[AuditEventOut]
    total: int
    limit: int
    offset: int


MAX_SLA_MINUTES = 60 * 24 * 90


class SlaPolicyOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    priority: TicketPriority
    first_response_minutes: int
    resolution_minutes: int
    updated_at: datetime


class SlaPolicyUpdate(BaseModel):
    first_response_minutes: int = Field(ge=1, le=MAX_SLA_MINUTES)
    resolution_minutes: int = Field(ge=1, le=MAX_SLA_MINUTES)

    @model_validator(mode="after")
    def _check_order(self) -> "SlaPolicyUpdate":
        if self.resolution_minutes < self.first_response_minutes:
            raise ValueError("resolution target cannot be shorter than first response target")
        return self
