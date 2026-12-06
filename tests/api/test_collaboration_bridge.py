"""New household sharing must respect the existing document authorization boundary."""
from backend import api
from backend.auth import AuthenticatedIdentity
from backend.models import Document


def test_existing_account_bootstrap_keeps_identity_membership_and_documents(client, cognito_tokens):
    old_profile = client.get("/auth/me").json()
    household = client.post("/v1/households", json={"name": "Existing home"}).json()
    hid = household["id"]
    with client.testing_session_local() as session:
        session.add(Document(household_id=hid, entry_id="existing", doc_type="manual", source_name="Existing manual.pdf"))
        session.commit()
    access = cognito_tokens.access_token(sub="dev-user-sub")
    identity = cognito_tokens.id_token(sub="dev-user-sub", email="dev@example.com", access_token=access)
    response = client.post("/v1/auth/bootstrap", json={"id_token": identity, "access_token": access})
    assert response.status_code == 200
    assert response.json()["id"] == old_profile["id"]
    api.app.dependency_overrides.pop(api.get_current_identity)
    headers = {"Authorization": f"Bearer {access}"}
    assert client.get("/v1/households", headers=headers).json()[0]["id"] == hid
    documents = client.get("/documents", params={"household_id": hid}, headers=headers)
    assert documents.status_code == 200
    assert documents.json()[0]["entry_id"] == "existing"


def test_shared_membership_controls_existing_document_access(client, cognito_tokens):
    owner_identity = AuthenticatedIdentity(subject="dev-user-sub", email="dev@example.com")
    assert client.get("/auth/me").status_code == 200
    household = client.post("/v1/households", json={"name": "Shared home"}).json()
    hid = household["id"]
    with client.testing_session_local() as session:
        session.add(Document(household_id=hid, entry_id="manual", doc_type="manual", source_name="Manual.pdf"))
        session.commit()
    invite = client.post(f"/v1/households/{hid}/invitations", json={"email": "member@example.com"}).json()

    tokens = {}
    profiles = {}
    for name in ("member", "outsider"):
        access = cognito_tokens.access_token(sub=f"{name}-sub")
        identity = cognito_tokens.id_token(sub=f"{name}-sub", email=f"{name}@example.com", access_token=access)
        response = client.post("/v1/auth/bootstrap", json={"id_token": identity, "access_token": access})
        assert response.status_code == 200
        profiles[name] = response.json()
        tokens[name] = {"Authorization": f"Bearer {access}"}
    api.app.dependency_overrides.pop(api.get_current_identity)
    joined = client.post("/v1/invitations/accept", json={"token": invite["token"]}, headers=tokens["member"])
    assert joined.status_code == 200, joined.text
    response = client.get("/documents", params={"household_id": hid}, headers=tokens["member"])
    assert response.status_code == 200
    assert response.json()[0]["entry_id"] == "manual"
    assert client.get("/documents", params={"household_id": hid}, headers=tokens["outsider"]).status_code == 403

    api.app.dependency_overrides[api.get_current_identity] = lambda: owner_identity
    assert client.delete(f"/v1/households/{hid}/members/{profiles['member']['id']}").status_code == 204
    api.app.dependency_overrides.pop(api.get_current_identity)
    assert client.get("/documents", params={"household_id": hid}, headers=tokens["member"]).status_code == 403
