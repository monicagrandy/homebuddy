from sqlalchemy import select

from backend import api
from backend.auth import AuthenticatedIdentity
from backend.models import Document, IngestionJob
from backend.services.document_jobs import DocumentJobRunner


def test_reindex_keeps_original_and_reuses_pending_job_without_agent_access(client):
    client.get("/auth/me")
    hid = client.post("/v1/households", json={"name": "Home"}).json()["id"]
    original = b"%PDF-original"
    with client.testing_session_local() as session:
        doc = Document(household_id=hid, entry_id="original", source_name="Existing", doc_type="manual", file_bytes=original)
        session.add(doc)
        session.commit()
        doc_id = doc.id
    path = f"/documents/original/reindex?household_id={hid}"
    first = client.post(path)
    assert first.status_code == 202, first.text
    assert client.post(path).json()["job_id"] == first.json()["job_id"]
    with client.testing_session_local() as session:
        assert session.get(Document, doc_id).file_bytes == original
        assert session.get(Document, doc_id).status == "indexing"
        assert not session.get(IngestionJob, first.json()["job_id"]).created_document
    # A failed refresh cannot delete the original PDF.
    class BrokenIngestion:
        def index(self, **_):
            raise ValueError("Failed redaction")
    runner = DocumentJobRunner(session_factory=client.testing_session_local, ingestion_service_factory=BrokenIngestion)
    runner.run_next()
    with client.testing_session_local() as session:
        assert session.get(Document, doc_id).file_bytes == original
        assert session.get(Document, doc_id).status == "ready"
    api.app.dependency_overrides[api.get_current_identity] = lambda: AuthenticatedIdentity(subject="outsider", email="out@example.com")
    client.get("/auth/me")
    assert client.post(path).status_code == 404


def test_reindex_never_downloads_an_unstored_source_url(client):
    client.get("/auth/me")
    hid = client.post("/v1/households", json={"name": "Home"}).json()["id"]
    with client.testing_session_local() as session:
        session.add(Document(household_id=hid, entry_id="remote", source_name="Remote", doc_type="manual", source_url="http://127.0.0.1/secret"))
        session.commit()
    assert client.post(f"/documents/remote/reindex?household_id={hid}").status_code == 422
