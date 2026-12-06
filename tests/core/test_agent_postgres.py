"""Real PostgreSQL checks for migration preservation and concurrent capabilities."""
from concurrent.futures import ThreadPoolExecutor, TimeoutError
import threading
from uuid import uuid4

from fastapi import HTTPException
import pytest
from sqlalchemy import func, select
from sqlalchemy.orm import sessionmaker

from backend.agent_access import schemas, service as grants, tools
from backend.core import service
from backend.models import Document, DocumentChunk, HouseholdMember, TodoList, User
from backend.migrations import downgrade_database, upgrade_database
from backend.services.accounts import delete_account
from test_migrations import postgres_engine  # noqa: F401


def seed(engine):
    upgrade_database(engine)
    factory = sessionmaker(bind=engine, autoflush=False)
    with factory() as session:
        owner = User(cognito_sub="admin", email="admin@example.com", email_verified=True)
        member = User(cognito_sub="member", email="member@example.com", email_verified=True)
        session.add_all([owner, member])
        session.flush()
        household = service.create_household(session, owner.id, name="Home", zip_code="", home_type="")
        session.add(HouseholdMember(household_id=household.id, user_id=member.id, role="member"))
        session.flush()
        grant, token = grants.create(session, member, household.id,
            schemas.ConnectionCreate(scopes=["lists:read", "lists:write"]))
        result = factory, owner.id, member.id, household.id, grant.id, token
        session.commit()
        return result


def test_concurrent_agent_retries_create_exactly_one_list(postgres_engine):
    factory, _, _, _, _, token = seed(postgres_engine)
    payload = schemas.CreateList(name="One list", request_id=uuid4())
    start = threading.Barrier(2)

    def write():
        start.wait(timeout=5)
        return tools.invoke(factory, token, "create_list", payload)

    with ThreadPoolExecutor(max_workers=2) as pool:
        a, b = pool.submit(write), pool.submit(write)
        assert a.result(timeout=10) == b.result(timeout=10)
    with factory() as session:
        assert session.scalar(select(func.count()).select_from(TodoList)) == 1


@pytest.mark.parametrize("action", ["revoke", "remove_member", "delete_account"])
def test_authority_changes_serialize_with_inflight_agent_write(postgres_engine, monkeypatch, action):
    factory, owner, member, hid, gid, token = seed(postgres_engine)
    entered, release = threading.Event(), threading.Event()
    original = tools.run

    def blocked(*args):
        entered.set()
        assert release.wait(timeout=5)
        return original(*args)

    monkeypatch.setattr(tools, "run", blocked)

    def cleanup():
        with factory() as session:
            if action == "revoke":
                grants.revoke(session, owner, hid, gid)
            elif action == "remove_member":
                service.change_member(session, owner, hid, member, remove=True)
            else:
                delete_account(session, member)
            session.commit()

    with ThreadPoolExecutor(max_workers=2) as pool:
        write = pool.submit(tools.invoke, factory, token, "create_list", schemas.CreateList(name="Before revocation", request_id=uuid4()))
        assert entered.wait(timeout=5)
        change = pool.submit(cleanup)
        try:
            with pytest.raises(TimeoutError):
                change.result(timeout=0.1)
        finally:
            release.set()
        assert write.result(timeout=10)["name"] == "Before revocation"
        change.result(timeout=10)
    with pytest.raises(HTTPException) as exc:
        tools.invoke(factory, token, "list_lists", schemas.Page())
    assert exc.value.status_code == 401


def test_agent_upgrade_preserves_legacy_document_text_without_marking_it_verified(postgres_engine):
    upgrade_database(postgres_engine, "0007_household_collaboration")
    # The old schema doesn't have redaction_version, so insert using SQL.
    from sqlalchemy import text
    with postgres_engine.begin() as connection:
        connection.execute(text("INSERT INTO households(id,name,zip_code,home_type) VALUES(1,'Home','','')"))
        connection.execute(text("INSERT INTO document_chunks(household_id,entry_id,doc_type,chunk_index,source,text) VALUES(1,'old','manual',0,'old','Existing private text')"))
    upgrade_database(postgres_engine)
    with postgres_engine.connect() as connection:
        assert connection.execute(text("SELECT text,redaction_version FROM document_chunks")).one() == ("Existing private text", None)
    downgrade_database(postgres_engine, "0007_household_collaboration")
    with postgres_engine.connect() as connection:
        assert connection.execute(text("SELECT text FROM document_chunks")).scalar_one() == "Existing private text"
