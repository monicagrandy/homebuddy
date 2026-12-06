"""The versioned collaboration API; separate from legacy maintenance task contracts."""
from datetime import date, datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, EmailStr, Field, StringConstraints, model_validator

Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=120)]
Title = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]
Version = Annotated[int, Field(strict=True, ge=1)]


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Output(BaseModel):
    model_config = ConfigDict(from_attributes=True)


class HouseholdCreateV1(Input):
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=50)]
    zip_code: Annotated[str, Field(max_length=20)] = ""
    home_type: Annotated[str, Field(max_length=50)] = ""


class HouseholdOutV1(Output):
    id: int
    name: str
    zip_code: str
    home_type: str
    role: Literal["owner", "member"]


class MemberOut(BaseModel):
    user_id: int
    display_name: str | None
    email: str
    role: Literal["owner", "member"]


class MemberUpdate(Input):
    role: Literal["owner", "member"]


class InvitationCreate(Input):
    email: EmailStr


class InvitationAccept(Input):
    token: Annotated[str, Field(min_length=32, max_length=200)]


class InvitationOut(Output):
    id: int
    household_id: int
    email: str
    status: str
    created_at: datetime
    expires_at: datetime | None
    accepted_at: datetime | None


class InvitationCreated(InvitationOut):
    # Returned only once to the owner; only its hash is stored.
    token: str


class ListCreate(Input):
    name: Name


class ListUpdate(Input):
    name: Name
    version: Version


class ListOut(Output):
    id: int
    household_id: int
    name: str
    version: int
    created_by_user_id: int | None
    updated_by_user_id: int | None
    created_at: datetime
    updated_at: datetime


class ItemCreate(Input):
    title: Title
    notes: Annotated[str | None, Field(max_length=10000)] = None
    due_date: date | None = None
    assignee_user_id: Annotated[int | None, Field(gt=0)] = None


class ItemUpdate(Input):
    version: Version
    title: Title | None = None
    notes: Annotated[str | None, Field(max_length=10000)] = None
    due_date: date | None = None
    assignee_user_id: Annotated[int | None, Field(gt=0)] = None
    completed: bool | None = None

    @model_validator(mode="after")
    def validate_changes(self):
        changes = self.model_fields_set - {"version"}
        if not changes:
            raise ValueError("Supply at least one change.")
        for field in ("title", "completed"):
            if field in changes and getattr(self, field) is None:
                raise ValueError(f"{field} cannot be null.")
        return self


class ItemOut(Output):
    id: int
    household_id: int
    list_id: int
    title: str
    notes: str | None
    due_date: date | None
    assignee_user_id: int | None
    completed: bool
    completed_at: datetime | None
    version: int
    created_by_user_id: int | None
    updated_by_user_id: int | None
    created_at: datetime
    updated_at: datetime
