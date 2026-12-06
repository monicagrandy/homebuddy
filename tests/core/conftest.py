"""Core tests use real migrations and foreign keys, without importing legacy AI routes."""
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, event
from sqlalchemy.orm import sessionmaker

from backend import core_api
from backend.auth import AuthenticatedIdentity, get_current_identity
from backend.db import get_session
from backend.migrations import upgrade_database
from backend.services.identity import get_or_create_user


@pytest.fixture
def core(tmp_path, monkeypatch):
    engine = create_engine(f"sqlite:///{tmp_path / 'core.db'}", connect_args={"check_same_thread": False})
    upgrade_database(engine)

    @event.listens_for(engine, "connect")
    def enforce_fks(connection, _):
        connection.execute("PRAGMA foreign_keys=ON")

    # Migrations use SQLite batch table recreation, so enforce FKs afterwards.
    engine.dispose()
    sessions = sessionmaker(bind=engine, autoflush=False)
    monkeypatch.setattr(core_api, "engine", engine)
    monkeypatch.setattr(core_api, "upgrade_database", lambda _: None)
    identities = {}
    users = {}
    for name in ("owner", "member", "outsider"):
        identity = AuthenticatedIdentity(subject=f"{name}-sub", email=f"{name}@example.com",
                                         display_name=name.title(), email_verified=True)
        with sessions() as session:
            users[name] = get_or_create_user(session, identity, create_if_missing=True).id
        # Real access-token identities have no email; verified email comes from bootstrap.
        identities[name] = AuthenticatedIdentity(subject=identity.subject)

    active = ["owner"]

    def session_dependency():
        with sessions() as session:
            yield session

    core_api.app.dependency_overrides[get_session] = session_dependency
    core_api.app.dependency_overrides[get_current_identity] = lambda: identities[active[0]]
    try:
        with TestClient(core_api.app) as client:
            client.users = users
            client.sessions = sessions
            client.as_user = lambda name: active.__setitem__(0, name)
            yield client
    finally:
        core_api.app.dependency_overrides.clear()
        engine.dispose()
