"""User bootstrap shared by the core API and the legacy document application."""

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from backend.auth import AuthenticatedIdentity, ensure_cognito_beta_access
from backend.models import User


def get_or_create_user(
    session: Session,
    identity: AuthenticatedIdentity,
    *,
    create_if_missing: bool = False,
) -> User:
    ensure_cognito_beta_access(identity)
    user = session.scalar(select(User).where(User.cognito_sub == identity.subject))
    if user is None:
        if not create_if_missing:
            raise HTTPException(
                status_code=401,
                detail="User profile has not been initialized. Sign in again to complete bootstrap.",
            )
        if not identity.email:
            raise HTTPException(
                status_code=401,
                detail="User profile has not been initialized. Sign in again to complete bootstrap.",
            )
        user = User(
            cognito_sub=identity.subject,
            email=identity.email,
            display_name=identity.display_name,
            email_verified=identity.email_verified,
        )
        try:
            session.add(user)
            session.commit()
            session.refresh(user)
            return user
        except IntegrityError:
            session.rollback()
            user = session.scalar(select(User).where(User.cognito_sub == identity.subject))
            if user is None:
                raise
            return user

    updated = False
    if identity.email and user.email_verified != identity.email_verified:
        user.email_verified = identity.email_verified
        updated = True
    if identity.email and user.email != identity.email:
        user.email = identity.email
        updated = True
    if identity.display_name and user.display_name != identity.display_name:
        user.display_name = identity.display_name
        updated = True
    if updated:
        session.commit()
        session.refresh(user)
    return user
