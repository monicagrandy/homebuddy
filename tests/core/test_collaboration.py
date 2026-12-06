from datetime import timedelta

import pytest
from sqlalchemy import select

from backend.core import service
from backend.models import HouseholdInvitation, HouseholdMember, TodoItem, TodoList, User
from backend.services.accounts import delete_account


def household(client):
    response = client.post("/v1/households", json={"name": "Our home"})
    assert response.status_code == 201, response.text
    return response.json()["id"]


def invite(client, hid, recipient="member"):
    response = client.post(f"/v1/households/{hid}/invitations", json={"email": f"{recipient}@example.com"})
    assert response.status_code == 201, response.text
    return response.json()


def join(client, hid):
    invitation = invite(client, hid)
    client.as_user("member")
    response = client.post("/v1/invitations/accept", json={"token": invitation["token"]})
    assert response.status_code == 200, response.text
    client.as_user("owner")
    return invitation


def todo_list(client, hid):
    response = client.post(f"/v1/households/{hid}/lists", json={"name": "Shopping"})
    assert response.status_code == 201, response.text
    return f"/v1/households/{hid}/lists/{response.json()['id']}"


def test_two_users_share_create_assign_complete_reopen_and_delete(core):
    hid = household(core)
    join(core, hid)
    path = todo_list(core, hid)
    created = core.post(path + "/items", json={"title": "Buy paint", "notes": "Blue",
        "assignee_user_id": core.users["member"], "due_date": "2026-12-12"})
    assert created.status_code == 201
    item = created.json()
    assert item["created_by_user_id"] == core.users["owner"]
    core.as_user("member")
    assert core.get("/v1/households").json()[0]["role"] == "member"
    assert len(core.get(f"/v1/households/{hid}/members").json()) == 2
    assert core.get(path + "/items").json() == [item]
    item_path = path + f"/items/{item['id']}"
    result = core.patch(item_path, json={"version": 1, "completed": True})
    assert result.status_code == 200, result.text
    item = result.json()
    assert item["completed_at"] is not None
    assert item["updated_by_user_id"] == core.users["member"]
    assert item["version"] == 2
    assert core.get(path + "/items?completed=false").json() == []
    assert core.patch(item_path, json={"version": 1, "title": "Stale"}).status_code == 409
    assert core.delete(item_path + "?version=1").status_code == 409
    core.as_user("owner")
    result = core.patch(item_path, json={"version": 2, "completed": False, "notes": None,
                                         "due_date": None, "assignee_user_id": None})
    assert result.status_code == 200
    assert result.json()["completed_at"] is None
    assert result.json()["notes"] is None
    assert core.delete(item_path + "?version=3").status_code == 204
    assert core.get(item_path).status_code == 404


def test_invitation_capability_is_hashed_bound_single_use_and_not_listed(core):
    hid = household(core)
    invitation = invite(core, hid)
    with core.sessions() as session:
        stored = session.get(HouseholdInvitation, invitation["id"])
        assert stored.token != invitation["token"]
        assert len(stored.token) == 64
    listing = core.get(f"/v1/households/{hid}/invitations").json()
    assert "token" not in listing[0]
    core.as_user("outsider")
    assert core.post("/v1/invitations/accept", json={"token": invitation["token"]}).status_code == 404
    core.as_user("member")
    assert core.post("/v1/invitations/accept", json={"token": invitation["token"]}).status_code == 200
    assert core.post("/v1/invitations/accept", json={"token": invitation["token"]}).status_code == 404
    assert core.post(f"/v1/households/{hid}/invitations", json={"email": "outsider@example.com"}).status_code == 403
    assert core.get(f"/v1/households/{hid}/invitations").status_code == 403


@pytest.mark.parametrize("invalid", ["expired", "revoked", "reissued", "legacy", "unverified"])
def test_unavailable_invitations_cannot_grant_membership(core, invalid):
    hid = household(core)
    invitation = invite(core, hid)
    with core.sessions() as session:
        record = session.get(HouseholdInvitation, invitation["id"])
        if invalid == "expired":
            record.expires_at = service.now() - timedelta(seconds=1)
        if invalid == "legacy":
            record.expires_at = None
        if invalid == "unverified":
            session.get(User, core.users["member"]).email_verified = False
        session.commit()
    if invalid == "revoked":
        assert core.delete(f"/v1/households/{hid}/invitations/{invitation['id']}").status_code == 204
    if invalid == "reissued":
        invite(core, hid)
    core.as_user("member")
    assert core.post("/v1/invitations/accept", json={"token": invitation["token"]}).status_code in (403, 404)
    assert core.get("/v1/households").json() == []


def test_cross_household_access_and_assignment_are_rejected(core):
    hid = household(core)
    path = todo_list(core, hid)
    item = core.post(path + "/items", json={"title": "Private"}).json()
    core.as_user("outsider")
    for method, suffix, payload in [
        ("get", "", None), ("get", "/items", None),
        ("post", "/items", {"title": "Intrusion"}),
        ("patch", f"/items/{item['id']}", {"version": 1, "completed": True}),
    ]:
        response = core.request(method, path + suffix, **({"json": payload} if payload else {}))
        assert response.status_code == 404
    own_hid = household(core)
    own_path = todo_list(core, own_hid)
    assert core.get(own_path + f"/items/{item['id']}").status_code == 404
    core.as_user("owner")
    assert core.post(path + "/items", json={"title": "Bad assignee", "assignee_user_id": core.users["outsider"]}).status_code == 422
    assert core.get(own_path).status_code == 404


def test_removing_member_revokes_access_and_unassigns_tasks(core):
    hid = household(core)
    join(core, hid)
    path = todo_list(core, hid)
    item = core.post(path + "/items", json={"title": "Do it", "assignee_user_id": core.users["member"]}).json()
    assert core.delete(f"/v1/households/{hid}/members/{core.users['member']}").status_code == 204
    result = core.get(path + f"/items/{item['id']}").json()
    assert result["assignee_user_id"] is None
    assert result["version"] == 2
    core.as_user("member")
    assert core.get(path).status_code == 404
    assert core.get("/v1/households").json() == []


def test_ownership_and_self_leave_rules(core):
    hid = household(core)
    join(core, hid)
    owner_path = f"/v1/households/{hid}/members/{core.users['owner']}"
    assert core.delete(owner_path).status_code == 409
    assert core.patch(owner_path, json={"role": "member"}).status_code == 409
    core.as_user("member")
    assert core.delete(owner_path).status_code == 403
    assert core.patch(owner_path, json={"role": "owner"}).status_code == 403
    core.as_user("owner")
    assert core.patch(f"/v1/households/{hid}/members/{core.users['member']}", json={"role": "owner"}).status_code == 204
    assert core.delete(owner_path).status_code == 204
    assert core.get(f"/v1/households/{hid}/members").status_code == 404


def test_list_versions_pagination_and_cascade(core):
    hid = household(core)
    path = todo_list(core, hid)
    item = core.post(path + "/items", json={"title": "One"}).json()
    core.post(path + "/items", json={"title": "Two"})
    assert core.get(path + "/items?limit=1&offset=1").json()[0]["title"] == "Two"
    assert core.patch(path, json={"name": "Jobs", "version": 1}).json()["version"] == 2
    assert core.patch(path, json={"name": "Old", "version": 1}).status_code == 409
    assert core.delete(path + "?version=1").status_code == 409
    assert core.delete(path + "?version=2").status_code == 204
    with core.sessions() as session:
        assert session.get(TodoItem, item["id"]) is None


@pytest.mark.parametrize("payload", [{"title": " "}, {"completed": None}, {"title": None}, {},
    {"completed": True, "household_id": 123}, {"title": "a" * 501}])
def test_invalid_item_updates_are_rejected(core, payload):
    hid = household(core)
    path = todo_list(core, hid)
    item = core.post(path + "/items", json={"title": "Original"}).json()
    assert core.patch(path + f"/items/{item['id']}", json={"version": 1, **payload}).status_code == 422
    assert core.get(path + f"/items/{item['id']}").json()["version"] == 1


def test_account_deletion_keeps_shared_lists_and_transfers_ownership(core):
    hid = household(core)
    join(core, hid)
    path = todo_list(core, hid)
    item = core.post(path + "/items", json={"title": "Keep", "assignee_user_id": core.users["owner"]}).json()
    with core.sessions() as session:
        assert delete_account(session, core.users["owner"]) == []
        assert session.get(User, core.users["owner"]) is None
        membership = session.scalar(select(HouseholdMember).where(HouseholdMember.user_id == core.users["member"]))
        assert membership.role == "owner"
        saved = session.get(TodoItem, item["id"])
        assert saved.created_by_user_id is None
        assert saved.updated_by_user_id is None
        assert saved.assignee_user_id is None
    core.as_user("member")
    assert core.get(path).status_code == 200


def test_deleting_sole_account_cascades_lists_and_items(core):
    hid = household(core)
    path = todo_list(core, hid)
    core.post(path + "/items", json={"title": "Temporary"})
    with core.sessions() as session:
        assert delete_account(session, core.users["owner"]) == [hid]
        assert session.scalar(select(TodoItem)) is None
        assert session.scalar(select(TodoList)) is None


def test_conditional_updates_reject_another_sessions_stale_read(core):
    from fastapi import HTTPException

    hid = household(core)
    path = todo_list(core, hid)
    item = core.post(path + "/items", json={"title": "Original"}).json()
    with core.sessions() as first, core.sessions() as second:
        stale = second.get(TodoItem, item["id"])
        assert stale.version == 1
        service.update_item(first, core.users["owner"], hid, item["list_id"], item["id"], version=1, title="New")
        first.commit()
        with pytest.raises(HTTPException) as error:
            service.update_item(second, core.users["owner"], hid, item["list_id"], item["id"], version=stale.version,
                                completed=True)
        assert error.value.status_code == 409
        second.rollback()
    saved = core.get(path + f"/items/{item['id']}").json()
    assert saved["title"] == "New"
    assert saved["completed"] is False


def test_real_signed_tokens_bootstrap_verified_email_and_require_auth(core, cognito_tokens):
    from backend import core_api
    from backend.auth import get_current_identity

    core_api.app.dependency_overrides.pop(get_current_identity)
    assert core.get("/v1/households").status_code == 401
    access = cognito_tokens.access_token(sub="new-user")
    identity = cognito_tokens.id_token(sub="new-user", email="new@example.com", access_token=access)
    response = core.post("/v1/auth/bootstrap", json={"id_token": identity, "access_token": access})
    assert response.status_code == 200, response.text
    with core.sessions() as session:
        assert session.get(User, response.json()["id"]).email_verified is True
    headers = {"Authorization": f"Bearer {access}"}
    assert core.get("/v1/auth/me", headers=headers).status_code == 200
    assert core.post("/v1/households", json={"name": "Verified home"}, headers=headers).status_code == 201
    assert core.get("/v1/households", headers={"Authorization": f"Bearer {identity}"}).status_code == 401


def test_nonmember_cannot_join_by_forging_household_or_role(core):
    hid = household(core)
    core.as_user("outsider")
    assert core.post("/v1/households", json={"name": "Fake", "role": "owner"}).status_code == 422
    assert core.post(f"/v1/households/{hid}/invitations", json={"email": "outsider@example.com"}).status_code == 404


def test_core_account_deletion_is_retryable_after_cognito_failure(core):
    from backend import core_api
    from backend.services.accounts import configured_user_deleter

    class Cognito:
        calls = 0

        def delete(self, username):
            self.calls += 1
            assert username == "owner-sub"
            if self.calls == 1:
                raise RuntimeError("Temporary failure")

    cognito = Cognito()
    core_api.app.dependency_overrides[configured_user_deleter] = lambda: cognito
    hid = household(core)
    path = todo_list(core, hid)
    core.post(path + "/items", json={"title": "Temporary"})
    assert core.delete("/v1/me").status_code == 502
    with core.sessions() as session:
        assert session.get(User, core.users["owner"]) is None
        assert session.scalar(select(TodoItem)) is None
    assert core.delete("/v1/me").status_code == 204
    assert cognito.calls == 2
