"""Original PDF access is authenticated and isolated from agent-facing redacted chunks."""
from backend import api
from backend.auth import AuthenticatedIdentity
from backend.models import Document


def test_original_pdf_is_available_only_to_members_of_its_household(client):
    assert client.get("/auth/me").status_code == 200
    hid = client.post("/v1/households", json={"name": "Home"}).json()["id"]
    content = b"%PDF-1.4\noriginal unredacted household file"
    with client.testing_session_local() as session:
        session.add(Document(household_id=hid, entry_id="manual", doc_type="manual", source_name='Warranty "notes"', file_bytes=content))
        session.commit()
    path = "/documents/manual/file"
    response = client.get(path, params={"household_id": hid})
    assert response.status_code == 200
    assert response.content == content
    assert response.headers["content-type"] == "application/pdf"
    assert response.headers["cache-control"] == "private, no-store"
    assert response.headers["x-content-type-options"] == "nosniff"
    assert "%22notes%22.pdf" in response.headers["content-disposition"]
    assert client.get("/documents/missing/file", params={"household_id": hid}).status_code == 404

    api.app.dependency_overrides[api.get_current_identity] = lambda: AuthenticatedIdentity(subject="other", email="other@example.com")
    client.get("/auth/me")
    assert client.get(path, params={"household_id": hid}).status_code == 403
    api.app.dependency_overrides.pop(api.get_current_identity)
    assert client.get(path, params={"household_id": hid}).status_code == 401


def test_document_source_urls_do_not_become_authenticated_proxy_requests(client):
    client.get("/auth/me")
    hid = client.post("/v1/households", json={"name": "Home"}).json()["id"]
    with client.testing_session_local() as session:
        session.add(Document(household_id=hid, entry_id="remote", doc_type="manual", source_name="Remote", source_url="https://example.com/manual.pdf"))
        session.commit()
    assert client.get("/documents/remote/file", params={"household_id": hid}).status_code == 404
