"""Capabilities are issued by signed-in people, never by agents themselves."""
import hashlib
import re
import secrets
from datetime import timedelta, timezone
from uuid import uuid4

from fastapi import HTTPException
from sqlalchemy import func, select

from backend.core import service as households
from backend.models import AgentActivity, AgentConnection, AgentReceipt, Household, User


def utc(value):
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value


def create(session, user, household_id, payload):
    households.member(session, user.id, household_id, write=True)
    if not user.email_verified:
        raise HTTPException(403, "Verify your email and sign in again before connecting an agent.")
    active = session.scalar(select(func.count()).select_from(AgentConnection).where(
        AgentConnection.user_id == user.id, AgentConnection.household_id == household_id,
        AgentConnection.revoked_at.is_(None), AgentConnection.expires_at > households.now()))
    if active >= 20:
        raise HTTPException(409, "Revoke an existing agent connection before creating another.")
    token = "hbag_" + secrets.token_urlsafe(32)
    row = AgentConnection(id=str(uuid4()), user_id=user.id, household_id=household_id,
        name=payload.name, scopes=payload.scopes, token_hash=hashlib.sha256(token.encode()).hexdigest(),
        created_at=households.now(), expires_at=households.now() + timedelta(days=payload.expires_in_days))
    session.add(row)
    session.flush()
    return row, token


def connections(session, user_id, household_id, *, limit=100, offset=0):
    member = households.member(session, user_id, household_id)
    query = select(AgentConnection).where(AgentConnection.household_id == household_id)
    if member.role != "owner":
        query = query.where(AgentConnection.user_id == user_id)
    return session.scalars(query.order_by(AgentConnection.created_at.desc(), AgentConnection.id).limit(limit).offset(offset)).all()


def manageable(session, user_id, household_id, connection_id, *, write=False):
    member = households.member(session, user_id, household_id, write=write)
    row = session.get(AgentConnection, connection_id)
    if row is None or row.household_id != household_id or (row.user_id != user_id and member.role != "owner"):
        raise HTTPException(404, "Agent connection not found.")
    return row


def revoke(session, user_id, household_id, connection_id):
    row = manageable(session, user_id, household_id, connection_id, write=True)
    row.revoked_at = row.revoked_at or households.now()
    session.flush()


def authenticate(session, token, *, lock=False):
    error = HTTPException(401, "Agent connection is invalid, expired, or revoked.",
                          headers={"WWW-Authenticate": 'Bearer realm="HomeBuddy agent"'})
    if not token or not re.fullmatch(r"hbag_[A-Za-z0-9_-]{43}", token):
        raise error
    row = session.scalar(select(AgentConnection).where(
        AgentConnection.token_hash == hashlib.sha256(token.encode()).hexdigest()))
    if row is None:
        raise error
    if lock:
        # Same household lock as revocation, membership changes, and list writes.
        session.execute(select(Household.id).where(Household.id == row.household_id).with_for_update()).first()
        session.refresh(row)
    if row.revoked_at is not None or utc(row.expires_at) <= households.now():
        raise error
    user = session.get(User, row.user_id)
    if user is None or not user.email_verified:
        raise error
    try:
        households.member(session, row.user_id, row.household_id)
    except HTTPException:
        raise error from None
    return row


def activity(session, user_id, household_id, connection_id, limit):
    manageable(session, user_id, household_id, connection_id)
    return session.scalars(select(AgentActivity).where(
        AgentActivity.household_id == household_id, AgentActivity.connection_id == connection_id,
    ).order_by(AgentActivity.id.desc()).limit(limit)).all()
