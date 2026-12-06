from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import Field, StringConstraints, model_validator
from backend.core.schemas import Input, Output, Name, ItemCreate, ItemUpdate, Version

Scope = Literal["lists:read", "lists:write", "documents:read"]
ID = Annotated[int, Field(strict=True, gt=0)]


class ConnectionCreate(Input):
    name: Name = "Muse"
    scopes: list[Scope] = Field(default_factory=lambda: ["lists:read"], min_length=1, max_length=3)
    expires_in_days: Annotated[int, Field(strict=True, ge=1, le=90)] = 30

    @model_validator(mode="after")
    def normalize_scopes(self):
        self.scopes = sorted(set(self.scopes))
        if "lists:write" in self.scopes and "lists:read" not in self.scopes:
            raise ValueError("List write access also requires list read access.")
        return self


class ConnectionOut(Output):
    id: str
    household_id: int
    user_id: int
    name: str
    scopes: list[Scope]
    created_at: datetime
    expires_at: datetime
    revoked_at: datetime | None
    last_used_at: datetime | None


class ConnectionCreated(ConnectionOut):
    token: str


class ActivityOut(Output):
    id: int
    connection_id: str | None
    user_id: int | None
    tool: str
    status: int
    created_at: datetime


class Empty(Input):
    pass


class Page(Input):
    limit: Annotated[int, Field(strict=True, ge=1, le=100)] = 50
    offset: Annotated[int, Field(strict=True, ge=0, le=100000)] = 0


class ListID(Input):
    list_id: ID


class Write(Input):
    request_id: UUID


class CreateList(Write):
    name: Name


class RenameList(Write, ListID):
    name: Name
    version: Version


class DeleteList(Write, ListID):
    version: Version


class ListTodos(Page, ListID):
    completed: bool | None = None


class TodoID(ListID):
    item_id: ID


class CreateTodo(Write, ListID, ItemCreate):
    pass


class UpdateTodo(Write, TodoID, ItemUpdate):
    # ItemUpdate validates changes; routing identifiers are not changes.
    @model_validator(mode="after")
    def require_edit(self):
        if not self.model_fields_set.intersection({"title", "notes", "due_date", "assignee_user_id", "completed"}):
            raise ValueError("Supply at least one todo change.")
        return self


class DeleteTodo(Write, TodoID):
    version: Version


class SearchDocuments(Input):
    query: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]
    document_id: ID | None = None
    limit: Annotated[int, Field(strict=True, ge=1, le=10)] = 5


class ReadChunk(Input):
    chunk_id: ID
