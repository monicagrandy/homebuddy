from datetime import timedelta
from uuid import uuid4

import pytest
from sqlalchemy import select

from backend.agent_access import tools
from backend.auth import get_current_identity
from backend import core_api
from backend.core import service
from backend.models import AgentActivity, AgentConnection, AgentReceipt, Document, DocumentChunk, TodoList, User
from backend.services.accounts import delete_account
from test_collaboration import household, join, todo_list


@pytest.fixture(autouse=True)
def reset_agent_limits():
    from backend.rate_limit import limiter
    limiter.reset()
    yield
    limiter.reset()


def connection(core, hid, scopes=None):
    result = core.post(f"/v1/households/{hid}/agent-connections", json={
        "name": "My Muse", "scopes": scopes or ["lists:read", "lists:write", "documents:read"]})
    assert result.status_code == 201, result.text
    assert result.headers["cache-control"] == "no-store"
    return result.json()


def call(core, token, name, payload=None):
    return core.post("/agent/v1/tools/" + name, json=payload or {}, headers={"Authorization": "Bearer " + token})


def rpc(core, token, method, params=None):
    return core.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}},
        headers={"Authorization": "Bearer " + token, "Accept": "application/json, text/event-stream"})


def test_private_connection_shared_lists_and_retry_safety(core):
    hid = household(core)
    grant = connection(core, hid)
    token = grant["token"]
    assert call(core, token, "connection_info").json()["household_id"] == hid
    assert call(core, token, "list_lists").json()["untrusted_content"]
    key = str(uuid4())
    created = call(core, token, "create_list", {"name": "Weekend", "request_id": key})
    assert created.status_code == 200, created.text
    assert call(core, token, "create_list", {"name": "Weekend", "request_id": key}).json() == created.json()
    assert call(core, token, "create_list", {"name": "Different", "request_id": key}).status_code == 409
    lid = created.json()["id"]
    assert len(core.get(f"/v1/households/{hid}/lists").json()) == 1
    todo = call(core, token, "create_todo", {"list_id": lid, "title": "Buy paint", "request_id": str(uuid4())}).json()
    updated = call(core, token, "update_todo", {"list_id": lid, "item_id": todo["id"], "version": todo["version"],
        "completed": True, "request_id": str(uuid4())})
    assert updated.status_code == 200 and updated.json()["completed"]
    assert core.get(f"/v1/households/{hid}/lists/{lid}/items").json()[0]["completed"]
    edit_key = str(uuid4())
    edit = {"list_id": lid, "item_id": todo["id"], "version": 2, "title": "Paint", "request_id": edit_key}
    assert call(core, token, "update_todo", edit).status_code == 200
    assert call(core, token, "update_todo", {**edit, "notes": None}).status_code == 409
    assert call(core, token, "update_todo", {"list_id": lid, "item_id": todo["id"], "version": 1,
        "completed": False, "request_id": str(uuid4())}).status_code == 409
    assert call(core, token, "create_list", {"name": "No retry identity"}).status_code == 422
    assert call(core, token, "update_todo", {"list_id": lid, "item_id": todo["id"], "version": 2,
        "request_id": str(uuid4())}).status_code == 422
    assert call(core, token, "list_lists", {"household_id": hid}).status_code == 422
    delete_key = str(uuid4())
    assert call(core, token, "delete_list", {"list_id": lid, "version": 1, "request_id": delete_key}).json() == {"deleted": True}
    assert call(core, token, "delete_list", {"list_id": lid, "version": 1, "request_id": delete_key}).json() == {"deleted": True}
    with core.sessions() as session:
        row = session.get(AgentConnection, grant["id"])
        assert row.token_hash != token and len(row.token_hash) == 64
        assert row.last_used_at
        audits = session.scalars(select(AgentActivity)).all()
        assert {a.status for a in audits} == {200, 409}
        assert not hasattr(audits[0], "arguments")
    listing = core.get(f"/v1/households/{hid}/agent-connections").json()
    assert "token" not in listing[0] and "token_hash" not in listing[0]
    activity = core.get(f"/v1/households/{hid}/agent-connections/{grant['id']}/activity").json()
    assert activity and "Buy paint" not in str(activity) and token not in str(activity)


def test_scope_enforcement_and_no_credentials_in_urls(core):
    hid = household(core)
    grant = connection(core, hid, ["lists:read"])
    assert call(core, grant["token"], "list_lists").status_code == 200
    assert call(core, grant["token"], "create_list", {"name": "No", "request_id": str(uuid4())}).status_code == 403
    assert call(core, grant["token"], "list_documents").status_code == 403
    assert core.post("/agent/v1/tools/list_lists?token=" + grant["token"], json={}).status_code == 401
    for bad in ("", "hbag_" + "X" * 43, "arbitrary", "Bearer " + grant["token"]):
        assert call(core, bad, "list_lists").status_code == 401
    assert core.post(f"/v1/households/{hid}/agent-connections", json={"scopes": ["lists:write"]}).status_code == 422
    assert core.post(f"/v1/households/{hid}/agent-connections", json={"scopes": ["accounts:delete"]}).status_code == 422
    assert core.post(f"/v1/households/{hid}/agent-connections", json={"expires_in_days": 91}).status_code == 422
    core_api.app.dependency_overrides.pop(get_current_identity)
    # A capability is never a human login or a privilege-escalation path.
    for path in (f"/v1/households/{hid}/agent-connections", f"/v1/households/{hid}/invitations", "/v1/me"):
        response = core.request("DELETE" if path == "/v1/me" else "POST", path, json={},
                                headers={"Authorization": "Bearer " + grant["token"]})
        assert response.status_code == 401, response.text


@pytest.mark.parametrize("invalid", ["expired", "revoked", "unverified", "removed", "account_deleted"])
def test_credentials_stop_working_without_changing_other_connections(core, invalid):
    hid = household(core)
    join(core, hid)
    core.as_user("member")
    grant = connection(core, hid)
    core.as_user("owner")
    own = connection(core, hid)
    if invalid == "revoked":
        assert core.delete(f"/v1/households/{hid}/agent-connections/{grant['id']}").status_code == 204
    elif invalid == "removed":
        assert core.delete(f"/v1/households/{hid}/members/{core.users['member']}").status_code == 204
        # Rejoining must not resurrect a departed person's old capability.
        join(core, hid)
    else:
        with core.sessions() as session:
            if invalid == "expired":
                session.get(AgentConnection, grant["id"]).expires_at = service.now() - timedelta(seconds=1)
            elif invalid == "unverified":
                session.get(User, core.users["member"]).email_verified = False
            else:
                delete_account(session, core.users["member"])
            session.commit()
    assert call(core, grant["token"], "list_lists").status_code == 401
    assert rpc(core, grant["token"], "tools/list").status_code == 401
    assert call(core, own["token"], "list_lists").status_code == 200


def test_cross_household_and_grant_management_boundaries(core):
    hid = household(core)
    join(core, hid)
    owner = connection(core, hid)
    core.as_user("member")
    member = connection(core, hid)
    rows = core.get(f"/v1/households/{hid}/agent-connections").json()
    assert [r["id"] for r in rows] == [member["id"]]
    assert core.delete(f"/v1/households/{hid}/agent-connections/{owner['id']}").status_code == 404
    core.as_user("outsider")
    other = household(core)
    lid = core.post(f"/v1/households/{other}/lists", json={"name": "Private"}).json()["id"]
    assert core.post(f"/v1/households/{hid}/agent-connections", json={}).status_code == 404
    assert call(core, member["token"], "get_list", {"list_id": lid}).status_code == 404
    assert call(core, member["token"], "create_todo", {"list_id": lid, "title": "Intrusion", "request_id": str(uuid4())}).status_code == 404
    assert call(core, member["token"], "list_lists").json()["lists"] == []


def seed_document(core, hid, entry, *, verified=True, status="ready", text="Filter maintenance every month", index=0):
    with core.sessions() as session:
        doc = session.scalar(select(Document).where(Document.entry_id == entry, Document.household_id == hid))
        if doc is None:
            doc = Document(household_id=hid, entry_id=entry, source_name="private-original-name.pdf", doc_type="manual",
                           status=status, file_bytes=b"%PDF-raw-private", source_url="https://private.example/secret")
            session.add(doc)
            session.flush()
        chunk = DocumentChunk(household_id=hid, entry_id=entry, doc_type="manual", chunk_index=index,
            source="private-source", page=1, text=text, redaction_version=1 if verified else None)
        session.add(chunk)
        session.commit()
        return doc.id, chunk.id


def test_documents_are_scoped_verified_bounded_untrusted_and_do_not_call_a_model(core):
    hid = household(core)
    grant = connection(core, hid)
    did, cid = seed_document(core, hid, "safe")
    old_doc, old = seed_document(core, hid, "legacy", verified=False, text="Filter raw@example.com")
    pending_doc, pending = seed_document(core, hid, "pending", status="indexing")
    core.as_user("outsider")
    other = household(core)
    _, foreign = seed_document(core, other, "foreign")
    listing = call(core, grant["token"], "list_documents")
    assert listing.status_code == 200, listing.text
    assert {r["id"]: r["agent_ready"] for r in listing.json()["documents"]} == {did: True, old_doc: False, pending_doc: False}
    search = call(core, grant["token"], "search_documents", {"query": "filter"})
    assert search.status_code == 200, search.text
    assert [r["chunk_id"] for r in search.json()["matches"]] == [cid]
    assert search.json()["retrieval"] == "keyword"
    assert search.json()["matches"][0]["untrusted_content"] is True
    assert search.json()["matches"][0]["document_id"] == did
    assert "entry_id" not in search.json()["matches"][0]
    assert not any(s in search.text + listing.text for s in ("raw@example.com", "private-original-name", "private-source", "private.example", "%PDF"))
    for forbidden in (old, pending, foreign):
        assert call(core, grant["token"], "read_document_chunk", {"chunk_id": forbidden}).status_code == 404
    assert call(core, grant["token"], "search_documents", {"query": "filter", "document_id": old_doc}).json()["matches"] == []
    _, long = seed_document(core, hid, "safe", text="filter " * 600, index=1)
    read = call(core, grant["token"], "read_document_chunk", {"chunk_id": long}).json()
    assert len(read["text"]) == 2000 and read["truncated"]
    assert call(core, grant["token"], "search_documents", {"query": "%_"}).status_code == 422


def test_mcp_sdk_protocol_calls_share_rest_authorization_and_database(core):
    hid = household(core)
    grant = connection(core, hid)
    token = grant["token"]
    init = rpc(core, token, "initialize", {"protocolVersion": "2025-11-25", "capabilities": {},
        "clientInfo": {"name": "private-test", "version": "1"}})
    assert init.status_code == 200, init.text
    assert init.json()["result"]["serverInfo"]["name"] == "HomeBuddy"
    listing = rpc(core, token, "tools/list")
    assert listing.status_code == 200, listing.text
    assert {t["name"] for t in listing.json()["result"]["tools"]} == set(tools.TOOLS)
    payload = {"name": "From MCP", "request_id": str(uuid4())}
    result = rpc(core, token, "tools/call", {"name": "create_list", "arguments": {"payload": payload}})
    assert result.status_code == 200, result.text
    assert not result.json()["result"].get("isError"), result.text
    assert call(core, token, "list_lists").json()["lists"][0]["name"] == "From MCP"
    # Durable receipts also protect retries that switch transports.
    assert call(core, token, "create_list", payload).json()["name"] == "From MCP"
    assert len(core.get(f"/v1/households/{hid}/lists").json()) == 1
    read_only = connection(core, hid, ["lists:read"])
    denied = rpc(core, read_only["token"], "tools/call", {"name": "create_list", "arguments": {"payload": payload}})
    assert denied.json()["result"]["isError"]
    assert "403" in denied.text
    assert core.delete(f"/v1/households/{hid}/agent-connections/{grant['id']}").status_code == 204
    assert rpc(core, token, "tools/list").status_code == 401


def test_transport_origin_limits_and_narrow_connector_contract(core, monkeypatch):
    hid = household(core)
    grant = connection(core, hid)
    auth = {"Authorization": "Bearer " + grant["token"]}
    for path in ("/mcp", "/agent/v1/tools/list_lists"):
        assert core.post(path, json={}, headers={**auth, "Origin": "https://evil.example"}).status_code == 403
        assert core.post(path, content=b"X" * 65537, headers=auth).status_code == 413
    schema = core.get("/agent/openapi.json")
    assert schema.status_code == 200
    assert schema.json()["security"] == [{"AgentToken": []}]
    assert all(p.startswith("/agent/v1/tools/") for p in schema.json()["paths"])
    assert "token_hash" not in schema.text and "/auth/bootstrap" not in schema.text
    from backend.config import settings
    from backend.rate_limit import limiter
    limiter.reset()
    monkeypatch.setattr(settings, "agent_requests_per_minute", 1)
    assert call(core, grant["token"], "list_lists").status_code == 200
    assert call(core, grant["token"], "list_lists").status_code == 429
    limiter.reset()


def test_official_mcp_client_connects_without_transport_adapters(core):
    import anyio
    from contextlib import asynccontextmanager
    import httpx
    from fastapi import FastAPI
    from mcp import ClientSession
    from mcp.client.streamable_http import streamable_http_client
    from backend.agent_access.transport import agent_lifespan, attach_agent_interface

    hid = household(core)
    token = connection(core, hid)["token"]

    @asynccontextmanager
    async def life(app):
        async with agent_lifespan(app, core.sessions.kw["bind"]):
            yield

    app = FastAPI(lifespan=life)
    attach_agent_interface(app)

    async def check():
        async with app.router.lifespan_context(app):
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),
                headers={"Authorization": "Bearer " + token}) as http:
                async with streamable_http_client("http://testserver/mcp", http_client=http) as (read, write, _):
                    async with ClientSession(read, write) as client:
                        await client.initialize()
                        result = await client.call_tool("connection_info", {"payload": {}})
                        assert not result.isError, result
                        assert result.structuredContent["household_id"] == hid
                        assert not result.isError
    anyio.run(check)


def test_every_agent_list_tool_preserves_versions_and_assignee_boundaries(core):
    hid = household(core)
    join(core, hid)
    token = connection(core, hid)["token"]
    members = call(core, token, "list_members").json()["members"]
    assert len(members) == 2 and all("email" not in m for m in members)
    todo_list = call(core, token, "create_list", {"name": "Jobs", "request_id": str(uuid4())}).json()
    lid = todo_list["id"]
    renamed = call(core, token, "rename_list", {"list_id": lid, "name": "Projects", "version": 1, "request_id": str(uuid4())})
    assert renamed.json()["version"] == 2
    assert call(core, token, "get_list", {"list_id": lid}).json()["name"] == "Projects"
    todo = call(core, token, "create_todo", {"list_id": lid, "title": "Fix door", "notes": "Squeaky", "due_date": "2027-01-01",
        "assignee_user_id": core.users["member"], "request_id": str(uuid4())}).json()
    ids = {"list_id": lid, "item_id": todo["id"]}
    assert call(core, token, "get_todo", ids).json()["notes"] == "Squeaky"
    assert len(call(core, token, "list_todos", {"list_id": lid, "completed": False}).json()["items"]) == 1
    assert call(core, token, "update_todo", {**ids, "version": 1, "assignee_user_id": core.users["outsider"], "request_id": str(uuid4())}).status_code == 422
    updated = call(core, token, "update_todo", {**ids, "version": 1, "notes": None, "due_date": None,
        "assignee_user_id": None, "completed": True, "request_id": str(uuid4())}).json()
    assert updated["notes"] is None and updated["due_date"] is None and updated["assignee_user_id"] is None
    assert call(core, token, "list_todos", {"list_id": lid, "completed": False}).json()["items"] == []
    key = str(uuid4())
    assert call(core, token, "delete_todo", {**ids, "version": 2, "request_id": key}).json() == {"deleted": True}
    assert call(core, token, "delete_todo", {**ids, "version": 2, "request_id": key}).json() == {"deleted": True}
    assert call(core, token, "get_todo", ids).status_code == 404


def test_connection_controls_require_verified_identity_and_paginate(core):
    hid = household(core)
    for _ in range(3):
        connection(core, hid)
    first = core.get(f"/v1/households/{hid}/agent-connections?limit=2").json()
    second = core.get(f"/v1/households/{hid}/agent-connections?limit=2&offset=2").json()
    assert len(first) == 2 and len(second) == 1 and first[0]["id"] != second[0]["id"]
    with core.sessions() as session:
        session.get(User, core.users["owner"]).email_verified = False
        session.commit()
    assert core.post(f"/v1/households/{hid}/agent-connections", json={}).status_code == 403
