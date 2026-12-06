"""Deleting an account: the user's data in Postgres, then their Cognito sign-in."""

from datetime import datetime, timezone

from fastapi import HTTPException
from sqlalchemy import delete, func, select, update
from sqlalchemy.orm import Session

from backend.config import get_logger, settings
from backend.models import (
    AgentActivity,
    AgentConnection,
    AgentReceipt,
    Asset,
    Case,
    ContractorSearchUsage,
    Conversation,
    ConversationMessage,
    Document,
    DocumentChunk,
    Household,
    HouseholdInvitation,
    HouseholdMember,
    IngestionJob,
    MaintenanceTask,
    TodoItem,
    TodoList,
    User,
)

logger = get_logger(__name__)

_BULK = {"synchronize_session": False}

# Children before parents. Postgres would cascade most of these, but deleting explicitly
# also works on SQLite (which doesn't enforce foreign keys by default) and keeps the order obvious.
_HOUSEHOLD_TABLES = (
    TodoItem,
    TodoList,
    DocumentChunk,
    ConversationMessage,
    Conversation,
    IngestionJob,
    Document,
    Case,
    MaintenanceTask,
    Asset,
    HouseholdInvitation,
    HouseholdMember,
)


def _delete_household(session: Session, household_id: int) -> None:
    connection_ids = select(AgentConnection.id).where(AgentConnection.household_id == household_id)
    session.execute(delete(AgentReceipt).where(AgentReceipt.connection_id.in_(connection_ids)), execution_options=_BULK)
    session.execute(delete(AgentActivity).where(AgentActivity.household_id == household_id), execution_options=_BULK)
    session.execute(delete(AgentConnection).where(AgentConnection.household_id == household_id), execution_options=_BULK)
    for model in _HOUSEHOLD_TABLES:
        session.execute(delete(model).where(model.household_id == household_id), execution_options=_BULK)
    session.execute(delete(Household).where(Household.id == household_id), execution_options=_BULK)


def _delete_personal_data(session: Session, *, user_id: int, household_id: int | None = None) -> None:
    conversation_ids = select(Conversation.id).where(Conversation.user_id == user_id)
    jobs = delete(IngestionJob).where(IngestionJob.user_id == user_id)
    if household_id is not None:
        conversation_ids = conversation_ids.where(Conversation.household_id == household_id)
        jobs = jobs.where(IngestionJob.household_id == household_id)
    ids = list(session.scalars(conversation_ids))
    if ids:
        session.execute(delete(ConversationMessage).where(ConversationMessage.conversation_id.in_(ids)), execution_options=_BULK)
        session.execute(delete(Conversation).where(Conversation.id.in_(ids)), execution_options=_BULK)
    session.execute(jobs, execution_options=_BULK)


def delete_account(session: Session, user_id: int) -> list[int]:
    """Delete the user and everything only they could see. Returns the ids of the households removed.

    A household the user is the only member of is deleted with all of its documents and chats.
    In a household shared with others, only the user's membership,
    conversations and jobs go; the documents they added stay for the others.
    """
    removed: list[int] = []
    # Match agent writes/revocation lock order: household first, then capability
    # and receipts. Lock multiple households in a stable order before cleanup.
    household_ids = list(session.scalars(select(HouseholdMember.household_id).where(
        HouseholdMember.user_id == user_id).order_by(HouseholdMember.household_id)))
    if household_ids:
        session.execute(select(Household.id).where(Household.id.in_(household_ids))
                        .order_by(Household.id).with_for_update()).all()
    connection_ids = list(session.scalars(select(AgentConnection.id).where(AgentConnection.user_id == user_id)))
    session.execute(update(AgentActivity).where(AgentActivity.user_id == user_id).values(user_id=None), execution_options=_BULK)
    if connection_ids:
        session.execute(update(AgentActivity).where(AgentActivity.connection_id.in_(connection_ids)).values(connection_id=None), execution_options=_BULK)
        session.execute(delete(AgentReceipt).where(AgentReceipt.connection_id.in_(connection_ids)), execution_options=_BULK)
        session.execute(delete(AgentConnection).where(AgentConnection.id.in_(connection_ids)), execution_options=_BULK)
    for membership in session.scalars(select(HouseholdMember).where(HouseholdMember.user_id == user_id)
                                      .order_by(HouseholdMember.household_id)).all():
        session.execute(select(Household.id).where(Household.id == membership.household_id).with_for_update()).first()
        others = session.scalar(
            select(func.count())
            .select_from(HouseholdMember)
            .where(HouseholdMember.household_id == membership.household_id, HouseholdMember.user_id != user_id)
        )
        if others:
            if membership.role == "owner":
                remaining = session.scalars(select(HouseholdMember).where(
                    HouseholdMember.household_id == membership.household_id,
                    HouseholdMember.user_id != user_id,
                ).order_by(HouseholdMember.id)).all()
                if not any(other.role == "owner" for other in remaining):
                    remaining[0].role = "owner"
                    session.flush()
            _delete_personal_data(session, user_id=user_id, household_id=membership.household_id)
            session.execute(
                update(Document)
                .where(Document.household_id == membership.household_id, Document.uploaded_by_user_id == user_id)
                .values(uploaded_by_user_id=None),
                execution_options=_BULK,
            )
            session.execute(delete(HouseholdMember).where(HouseholdMember.id == membership.id), execution_options=_BULK)
        else:
            _delete_household(session, membership.household_id)
            removed.append(membership.household_id)

    _delete_personal_data(session, user_id=user_id)
    # Preserve shared work and attribution for surviving users, clearing references
    # explicitly as well as through SET NULL (SQLite tests may disable FK actions).
    session.execute(update(TodoItem).where(TodoItem.assignee_user_id == user_id).values(
        assignee_user_id=None, version=TodoItem.version + 1, updated_at=datetime.now(timezone.utc),
    ), execution_options=_BULK)
    for model in (TodoList, TodoItem):
        for field in ("created_by_user_id", "updated_by_user_id"):
            session.execute(update(model).where(getattr(model, field) == user_id).values({field: None}),
                            execution_options=_BULK)
    session.execute(delete(ContractorSearchUsage).where(ContractorSearchUsage.user_id == user_id), execution_options=_BULK)
    session.execute(
        delete(HouseholdInvitation).where(HouseholdInvitation.invited_by_user_id == user_id), execution_options=_BULK
    )
    session.execute(delete(User).where(User.id == user_id), execution_options=_BULK)
    session.commit()
    return removed


class CognitoUserDeleter:
    """Deletes a user from the Cognito user pool (needs an IAM key allowed cognito-idp:AdminDeleteUser)."""

    def __init__(self, *, user_pool_id: str, region: str, client=None) -> None:
        self._user_pool_id = user_pool_id
        self._region = region
        self._client = client

    def _cognito(self):
        if self._client is None:
            import boto3

            self._client = boto3.client("cognito-idp", region_name=self._region)
        return self._client

    def delete(self, username: str) -> None:
        client = self._cognito()
        try:
            client.admin_delete_user(UserPoolId=self._user_pool_id, Username=username)
        except client.exceptions.UserNotFoundException:
            # Already deleted, e.g. by an earlier attempt: deleting is safe to retry.
            logger.info("Cognito user was already deleted")


def configured_user_deleter():
    if not settings.cognito_user_pool_id or not settings.cognito_region:
        return None
    return CognitoUserDeleter(user_pool_id=settings.cognito_user_pool_id, region=settings.cognito_region)


def delete_signed_in_account(session, identity, cognito):
    """Keep HTTP account deletion retryable if Cognito fails after local deletion."""
    user = session.scalar(select(User).where(User.cognito_sub == identity.subject))
    if user is not None:
        user_id = user.id
        removed = delete_account(session, user_id)
        logger.info("Deleted account user_id=%s households=%s", user_id, removed)
    if cognito is None:
        logger.warning("Cognito user deletion isn't configured; the sign-in account %s remains", identity.subject)
        return
    try:
        cognito.delete(identity.username or identity.subject)
    except Exception as exc:
        logger.exception("Could not delete the Cognito user %s", identity.subject)
        raise HTTPException(
            status_code=502,
            detail="Your Home Buddy data was deleted, but your sign-in account couldn't be closed. Please try again.",
        ) from exc
