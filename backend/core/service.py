"""Household collaboration rules shared by HTTP and future MCP adapters.

Callers commit once per operation. PostgreSQL household row locks serialize writes
with membership changes; conditional version updates also reject stale clients.
"""
import hashlib
import secrets
from datetime import datetime, timedelta, timezone

from fastapi import HTTPException
from sqlalchemy import delete, func, select, update
from sqlalchemy.orm import Session

from backend.models import AgentConnection, Household, HouseholdInvitation, HouseholdMember, TodoItem, TodoList, User

INVITATION_LIFETIME = timedelta(days=7)


def now():
    return datetime.now(timezone.utc)


def member(session: Session, user_id: int, household_id: int, *, write=False, owner=False):
    if write:
        session.execute(select(Household.id).where(Household.id == household_id).with_for_update()).first()
    membership = session.scalar(select(HouseholdMember).where(
        HouseholdMember.household_id == household_id, HouseholdMember.user_id == user_id,
    ))
    if membership is None:
        raise HTTPException(404, "Household not found.")
    if owner and membership.role != "owner":
        raise HTTPException(403, "Only household owners can perform that action.")
    return membership


def create_household(session, user_id, **values):
    household = Household(**values)
    session.add(household)
    session.flush()
    session.add(HouseholdMember(household_id=household.id, user_id=user_id, role="owner"))
    session.flush()
    return household


def household_list(session, user_id):
    return session.execute(select(Household, HouseholdMember.role).join(HouseholdMember).where(
        HouseholdMember.user_id == user_id,
    ).order_by(Household.id)).all()


def members(session, user_id, household_id):
    member(session, user_id, household_id)
    return session.execute(select(User, HouseholdMember.role).join(HouseholdMember).where(
        HouseholdMember.household_id == household_id,
    ).order_by(User.id)).all()


def _protect_last_owner(session, membership):
    if membership.role == "owner":
        owners = session.scalar(select(func.count()).select_from(HouseholdMember).where(
            HouseholdMember.household_id == membership.household_id, HouseholdMember.role == "owner",
        ))
        if owners <= 1:
            raise HTTPException(409, "Promote another member before removing or demoting the last owner.")


def change_member(session, actor_id, household_id, target_id, *, role=None, remove=False):
    actor = member(session, actor_id, household_id, write=True)
    if actor.role != "owner" and (not remove or actor_id != target_id):
        raise HTTPException(403, "Only household owners can perform that action.")
    target = session.scalar(select(HouseholdMember).where(
        HouseholdMember.household_id == household_id, HouseholdMember.user_id == target_id,
    ))
    if target is None:
        raise HTTPException(404, "Member not found.")
    if remove or role != target.role:
        _protect_last_owner(session, target)
    if remove:
        session.execute(update(AgentConnection).where(
            AgentConnection.household_id == household_id, AgentConnection.user_id == target_id,
            AgentConnection.revoked_at.is_(None),
        ).values(revoked_at=now()))
        session.execute(update(TodoItem).where(
            TodoItem.household_id == household_id, TodoItem.assignee_user_id == target_id,
        ).values(assignee_user_id=None, version=TodoItem.version + 1,
                 updated_at=now(), updated_by_user_id=actor_id))
        # Removing a member also invalidates outstanding invitations they issued.
        session.execute(update(HouseholdInvitation).where(
            HouseholdInvitation.household_id == household_id,
            HouseholdInvitation.invited_by_user_id == target_id,
            HouseholdInvitation.status == "pending",
        ).values(status="revoked"))
        session.delete(target)
    else:
        target.role = role
    session.flush()


def create_invitation(session, actor_id, household_id, email):
    member(session, actor_id, household_id, write=True, owner=True)
    email = str(email).casefold()
    existing = session.scalar(select(HouseholdMember.id).join(User).where(
        HouseholdMember.household_id == household_id, func.lower(User.email) == email,
    ))
    if existing is not None:
        raise HTTPException(409, "This user is already a household member.")
    # Reissuing an invitation revokes the previous capability for this recipient.
    session.execute(update(HouseholdInvitation).where(
        HouseholdInvitation.household_id == household_id,
        func.lower(HouseholdInvitation.email) == email,
        HouseholdInvitation.status == "pending",
    ).values(status="revoked"))
    token = secrets.token_urlsafe(32)
    invitation = HouseholdInvitation(
        household_id=household_id, email=email, role="member", status="pending",
        token=hashlib.sha256(token.encode()).hexdigest(), invited_by_user_id=actor_id,
        created_at=now(), expires_at=now() + INVITATION_LIFETIME,
    )
    session.add(invitation)
    session.flush()
    return invitation, token


def invitations(session, actor_id, household_id):
    member(session, actor_id, household_id, owner=True)
    return session.scalars(select(HouseholdInvitation).where(
        HouseholdInvitation.household_id == household_id,
    ).order_by(HouseholdInvitation.id)).all()


def revoke_invitation(session, actor_id, household_id, invitation_id):
    member(session, actor_id, household_id, write=True, owner=True)
    invitation = session.scalar(select(HouseholdInvitation).where(
        HouseholdInvitation.household_id == household_id, HouseholdInvitation.id == invitation_id,
    ))
    if invitation is None:
        raise HTTPException(404, "Invitation not found.")
    if invitation.status == "accepted":
        raise HTTPException(409, "Remove the member to revoke household access.")
    invitation.status = "revoked"
    session.flush()


def accept_invitation(session, user, token):
    if not user.email_verified:
        raise HTTPException(403, "Verify your email and sign in again before accepting an invitation.")
    invitation = session.scalar(select(HouseholdInvitation).where(
        HouseholdInvitation.token == hashlib.sha256(token.encode()).hexdigest(),
    ))
    if invitation is None:
        raise HTTPException(404, "Invitation not found or unavailable.")
    # The same lock used by membership and list writes protects acceptance/revocation.
    session.execute(select(Household.id).where(Household.id == invitation.household_id).with_for_update()).first()
    session.refresh(invitation)
    expires_at = invitation.expires_at
    if expires_at and expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=timezone.utc)
    if (invitation.status != "pending" or expires_at is None or expires_at <= now()
            or invitation.email.casefold() != user.email.casefold()):
        raise HTTPException(404, "Invitation not found or unavailable.")
    # A departing owner cannot leave a usable grant behind.
    member(session, invitation.invited_by_user_id, invitation.household_id, owner=True)
    membership = session.scalar(select(HouseholdMember).where(
        HouseholdMember.household_id == invitation.household_id, HouseholdMember.user_id == user.id,
    ))
    if membership is None:
        session.add(HouseholdMember(household_id=invitation.household_id, user_id=user.id, role="member"))
    invitation.status = "accepted"
    invitation.accepted_at = now()
    session.flush()
    return session.get(Household, invitation.household_id)


def get_list(session, user_id, household_id, list_id, *, write=False):
    member(session, user_id, household_id, write=write)
    todo_list = session.scalar(select(TodoList).where(TodoList.id == list_id, TodoList.household_id == household_id))
    if todo_list is None:
        raise HTTPException(404, "List not found.")
    return todo_list


def lists(session, user_id, household_id, *, limit, offset):
    member(session, user_id, household_id)
    return session.scalars(select(TodoList).where(TodoList.household_id == household_id)
                           .order_by(TodoList.id).limit(limit).offset(offset)).all()


def create_list(session, user_id, household_id, name):
    member(session, user_id, household_id, write=True)
    todo_list = TodoList(household_id=household_id, name=name,
                         created_by_user_id=user_id, updated_by_user_id=user_id)
    session.add(todo_list)
    session.flush()
    return todo_list


def _edit(session, model, entity, user_id, version, changes):
    result = session.execute(update(model).where(model.id == entity.id, model.version == version).values(
        **changes, version=model.version + 1, updated_at=now(), updated_by_user_id=user_id,
    ).execution_options(synchronize_session=False))
    if result.rowcount != 1:
        raise HTTPException(409, "This item changed. Refresh and retry with its current version.")
    session.refresh(entity)
    return entity


def update_list(session, user_id, household_id, list_id, *, version, name):
    entity = get_list(session, user_id, household_id, list_id, write=True)
    return _edit(session, TodoList, entity, user_id, version, {"name": name})


def delete_list(session, user_id, household_id, list_id, version):
    entity = get_list(session, user_id, household_id, list_id, write=True)
    if entity.version != version:
        raise HTTPException(409, "This list changed. Refresh and retry with its current version.")
    session.execute(delete(TodoItem).where(TodoItem.list_id == list_id, TodoItem.household_id == household_id))
    result = session.execute(delete(TodoList).where(
        TodoList.id == list_id, TodoList.household_id == household_id, TodoList.version == version,
    ).execution_options(synchronize_session=False))
    if result.rowcount != 1:
        # The request transaction rolls the child deletion back as well.
        raise HTTPException(409, "This list changed. Refresh and retry with its current version.")


def items(session, user_id, household_id, list_id, *, limit, offset, completed=None):
    get_list(session, user_id, household_id, list_id)
    query = select(TodoItem).where(TodoItem.household_id == household_id, TodoItem.list_id == list_id)
    if completed is not None:
        query = query.where(TodoItem.completed == completed)
    return session.scalars(query.order_by(TodoItem.id).limit(limit).offset(offset)).all()


def _assignee(session, household_id, user_id):
    if user_id is not None and session.scalar(select(HouseholdMember.id).where(
        HouseholdMember.household_id == household_id, HouseholdMember.user_id == user_id,
    )) is None:
        raise HTTPException(422, "Assignee must be a current household member.")


def create_item(session, user_id, household_id, list_id, **values):
    get_list(session, user_id, household_id, list_id, write=True)
    _assignee(session, household_id, values.get("assignee_user_id"))
    item = TodoItem(household_id=household_id, list_id=list_id, created_by_user_id=user_id,
                    updated_by_user_id=user_id, **values)
    session.add(item)
    session.flush()
    return item


def get_item(session, user_id, household_id, list_id, item_id, *, write=False):
    get_list(session, user_id, household_id, list_id, write=write)
    item = session.scalar(select(TodoItem).where(
        TodoItem.id == item_id, TodoItem.household_id == household_id, TodoItem.list_id == list_id,
    ))
    if item is None:
        raise HTTPException(404, "Item not found.")
    return item


def update_item(session, user_id, household_id, list_id, item_id, *, version, **changes):
    item = get_item(session, user_id, household_id, list_id, item_id, write=True)
    if "assignee_user_id" in changes:
        _assignee(session, household_id, changes["assignee_user_id"])
    if "completed" in changes and changes["completed"] != item.completed:
        changes["completed_at"] = now() if changes["completed"] else None
    return _edit(session, TodoItem, item, user_id, version, changes)


def delete_item(session, user_id, household_id, list_id, item_id, version):
    item = get_item(session, user_id, household_id, list_id, item_id, write=True)
    result = session.execute(delete(TodoItem).where(
        TodoItem.id == item.id, TodoItem.version == version,
    ).execution_options(synchronize_session=False))
    if result.rowcount != 1:
        raise HTTPException(409, "This item changed. Refresh and retry with its current version.")
