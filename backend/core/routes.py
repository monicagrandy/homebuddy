"""Versioned HTTP adapter. Business rules live in core.service."""
from typing import Annotated

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from backend.auth import get_current_identity, validate_cognito_id_token
from backend.core import schemas as dto, service
from backend.db import get_session
from backend.models import User
from backend.schemas import AuthBootstrapRequest, UserOut
from backend.services.identity import get_or_create_user
from backend.services.accounts import CognitoUserDeleter, configured_user_deleter, delete_signed_in_account

router = APIRouter(prefix="/v1", tags=["Household collaboration"])
DB = Annotated[Session, Depends(get_session)]


def current_user(session: DB, identity=Depends(get_current_identity)):
    return get_or_create_user(session, identity)


Actor = Annotated[User, Depends(current_user)]
Limit = Annotated[int, Query(ge=1, le=200)]
Offset = Annotated[int, Query(ge=0)]
Version = Annotated[int, Query(ge=1)]


def household_out(household, role):
    return dto.HouseholdOutV1(id=household.id, name=household.name, zip_code=household.zip_code,
                            home_type=household.home_type, role=role)


@router.post("/auth/bootstrap", response_model=UserOut)
def bootstrap(payload: AuthBootstrapRequest, session: DB):
    identity = validate_cognito_id_token(payload.id_token, access_token=payload.access_token)
    return get_or_create_user(session, identity, create_if_missing=True)


@router.get("/auth/me", response_model=UserOut)
def me(user: Actor):
    return user


@router.delete("/me", status_code=204)
def delete_me(session: DB, identity=Depends(get_current_identity),
              cognito: CognitoUserDeleter | None = Depends(configured_user_deleter)):
    delete_signed_in_account(session, identity, cognito)


@router.get("/households", response_model=list[dto.HouseholdOutV1])
def households(session: DB, user: Actor):
    return [household_out(household, role) for household, role in service.household_list(session, user.id)]


@router.post("/households", response_model=dto.HouseholdOutV1, status_code=201)
def create_household(payload: dto.HouseholdCreateV1, session: DB, user: Actor):
    household = service.create_household(session, user.id, **payload.model_dump())
    session.commit()
    return household_out(household, "owner")


@router.get("/households/{household_id}/members", response_model=list[dto.MemberOut])
def members(household_id: int, session: DB, user: Actor):
    return [dto.MemberOut(user_id=member.id, display_name=member.display_name, email=member.email, role=role)
            for member, role in service.members(session, user.id, household_id)]


@router.patch("/households/{household_id}/members/{user_id}", status_code=204)
def update_member(household_id: int, user_id: int, payload: dto.MemberUpdate, session: DB, user: Actor):
    service.change_member(session, user.id, household_id, user_id, role=payload.role)
    session.commit()


@router.delete("/households/{household_id}/members/{user_id}", status_code=204)
def remove_member(household_id: int, user_id: int, session: DB, user: Actor):
    service.change_member(session, user.id, household_id, user_id, remove=True)
    session.commit()


@router.post("/households/{household_id}/invitations", response_model=dto.InvitationCreated, status_code=201)
def invite(household_id: int, payload: dto.InvitationCreate, session: DB, user: Actor):
    invitation, token = service.create_invitation(session, user.id, household_id, payload.email)
    session.commit()
    return dto.InvitationCreated(**dto.InvitationOut.model_validate(invitation).model_dump(), token=token)


@router.get("/households/{household_id}/invitations", response_model=list[dto.InvitationOut])
def invitations(household_id: int, session: DB, user: Actor):
    return service.invitations(session, user.id, household_id)


@router.delete("/households/{household_id}/invitations/{invitation_id}", status_code=204)
def revoke(household_id: int, invitation_id: int, session: DB, user: Actor):
    service.revoke_invitation(session, user.id, household_id, invitation_id)
    session.commit()


@router.post("/invitations/accept", response_model=dto.HouseholdOutV1)
def accept(payload: dto.InvitationAccept, session: DB, user: Actor):
    household = service.accept_invitation(session, user, payload.token)
    membership = service.member(session, user.id, household.id)
    role = membership.role
    session.commit()
    return household_out(household, role)


@router.get("/households/{household_id}/lists", response_model=list[dto.ListOut])
def lists(household_id: int, session: DB, user: Actor, limit: Limit = 100, offset: Offset = 0):
    return service.lists(session, user.id, household_id, limit=limit, offset=offset)


@router.post("/households/{household_id}/lists", response_model=dto.ListOut, status_code=201)
def create_list(household_id: int, payload: dto.ListCreate, session: DB, user: Actor):
    result = service.create_list(session, user.id, household_id, payload.name)
    session.commit()
    return result


@router.get("/households/{household_id}/lists/{list_id}", response_model=dto.ListOut)
def get_list(household_id: int, list_id: int, session: DB, user: Actor):
    return service.get_list(session, user.id, household_id, list_id)


@router.patch("/households/{household_id}/lists/{list_id}", response_model=dto.ListOut)
def update_list(household_id: int, list_id: int, payload: dto.ListUpdate, session: DB, user: Actor):
    result = service.update_list(session, user.id, household_id, list_id, **payload.model_dump())
    session.commit()
    return result


@router.delete("/households/{household_id}/lists/{list_id}", status_code=204)
def delete_list(household_id: int, list_id: int, version: Version, session: DB, user: Actor):
    service.delete_list(session, user.id, household_id, list_id, version)
    session.commit()


@router.get("/households/{household_id}/lists/{list_id}/items", response_model=list[dto.ItemOut])
def items(household_id: int, list_id: int, session: DB, user: Actor,
          limit: Limit = 100, offset: Offset = 0, completed: bool | None = None):
    return service.items(session, user.id, household_id, list_id, limit=limit, offset=offset, completed=completed)


@router.post("/households/{household_id}/lists/{list_id}/items", response_model=dto.ItemOut, status_code=201)
def create_item(household_id: int, list_id: int, payload: dto.ItemCreate, session: DB, user: Actor):
    result = service.create_item(session, user.id, household_id, list_id, **payload.model_dump())
    session.commit()
    return result


@router.get("/households/{household_id}/lists/{list_id}/items/{item_id}", response_model=dto.ItemOut)
def get_item(household_id: int, list_id: int, item_id: int, session: DB, user: Actor):
    return service.get_item(session, user.id, household_id, list_id, item_id)


@router.patch("/households/{household_id}/lists/{list_id}/items/{item_id}", response_model=dto.ItemOut)
def update_item(household_id: int, list_id: int, item_id: int, payload: dto.ItemUpdate, session: DB, user: Actor):
    result = service.update_item(session, user.id, household_id, list_id, item_id,
                                 **payload.model_dump(exclude_unset=True))
    session.commit()
    return result


@router.delete("/households/{household_id}/lists/{list_id}/items/{item_id}", status_code=204)
def delete_item(household_id: int, list_id: int, item_id: int, version: Version, session: DB, user: Actor):
    service.delete_item(session, user.id, household_id, list_id, item_id, version)
    session.commit()
