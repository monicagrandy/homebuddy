"""Connection management accepts Cognito credentials, never agent credentials."""
from typing import Annotated

from fastapi import APIRouter, Query, Response

from backend.agent_access import schemas as dto, service
from backend.core.routes import Actor, DB, Limit, Offset

router = APIRouter(prefix="/v1/households/{household_id}/agent-connections", tags=["Agent connections"])


@router.get("", response_model=list[dto.ConnectionOut])
def connections(household_id: int, session: DB, user: Actor, limit: Limit = 100, offset: Offset = 0):
    return service.connections(session, user.id, household_id, limit=limit, offset=offset)


@router.post("", response_model=dto.ConnectionCreated, status_code=201)
def create(household_id: int, payload: dto.ConnectionCreate, response: Response, session: DB, user: Actor):
    row, token = service.create(session, user, household_id, payload)
    session.commit()
    response.headers["Cache-Control"] = "no-store"
    return dto.ConnectionCreated(**dto.ConnectionOut.model_validate(row).model_dump(), token=token)


@router.delete("/{connection_id}", status_code=204)
def revoke(household_id: int, connection_id: str, session: DB, user: Actor):
    service.revoke(session, user.id, household_id, connection_id)
    session.commit()


@router.get("/{connection_id}/activity", response_model=list[dto.ActivityOut])
def activity(household_id: int, connection_id: str, session: DB, user: Actor,
             limit: Annotated[int, Query(ge=1, le=100)] = 50):
    return service.activity(session, user.id, household_id, connection_id, limit)
