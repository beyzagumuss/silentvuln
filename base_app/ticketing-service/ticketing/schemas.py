from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from ticketing.models import Role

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
