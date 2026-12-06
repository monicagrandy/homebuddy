import pytest

from backend.ingestion.loader import DocumentLoadError
from backend.ingestion.pipeline import IngestionCancelled, IngestionPipeline


class StubLoader:
    def __init__(self, pages: list[str]):
        self.pages = pages

    def load_pages_from_upload(self, file_bytes: bytes) -> list[str]:
        return self.pages

    def load_pages_from_url(self, url: str) -> list[str]:
        return self.pages


class StubVectorStore:
    def __init__(self):
        self.calls: list[dict] = []

    def upsert_chunks(self, **kwargs) -> dict:
        self.calls.append(kwargs)
        return {
            "entry_id": kwargs["entry_id"],
            "household_id": kwargs["household_id"],
            "doc_type": kwargs["doc_type"],
            "chunks_indexed": len(kwargs["chunks"]),
        }


class StubGuardrail:
    def anonymize_input(self, text: str) -> dict:
        return {
            "status": "Success",
            "text": (
                text.replace("123-45-6789", "[US_SSN]")
                .replace("987654321", "[US_BANK_NUMBER]")
                .replace("4111 1111 1111 1111", "[CREDIT_CARD]")
                .replace("user@example.com", "[EMAIL_ADDRESS]")
            ),
        }


def test_ingest_upload_redacts_extracted_text_before_indexing():
    pipeline = IngestionPipeline(
        loader=StubLoader(
            [
                "Customer SSN 123-45-6789 and email user@example.com",
                "Card 4111 1111 1111 1111 appears on this page",
            ]
        ),
        vector_manager=StubVectorStore(),
        safety_guardrail=StubGuardrail(),
        chunk_size=500,
    )

    result = pipeline.ingest_upload_from_file(
        household_id=4,
        entry_id="sensitive-doc",
        file_bytes=b"fake-pdf",
        doc_type="warranty",
        session_id="demo-session",
    )

    assert result["chunks_indexed"] == 2
    chunks = pipeline.vector_manager.calls[0]["chunks"]
    assert all(chunk["redaction_version"] == 1 for chunk in chunks)
    assert chunks[0]["text"] == "Customer SSN [US_SSN] and email [EMAIL_ADDRESS]"
    assert chunks[1]["text"] == "Card [CREDIT_CARD] appears on this page"


def test_ingest_download_redacts_extracted_text_before_indexing():
    pipeline = IngestionPipeline(
        loader=StubLoader(["SSN 123-45-6789 from remote PDF"]),
        vector_manager=StubVectorStore(),
        safety_guardrail=StubGuardrail(),
        chunk_size=500,
    )

    result = pipeline.ingest_download_from_url(
        household_id=7,
        entry_id="remote-doc",
        url="https://example.com/remote.pdf",
        doc_type="manual",
        session_id="demo-session",
    )

    assert result["chunks_indexed"] == 1
    chunks = pipeline.vector_manager.calls[0]["chunks"]
    assert chunks[0]["text"] == "SSN [US_SSN] from remote PDF"


def test_ingest_upload_redacts_high_risk_personal_identifiers_but_keeps_business_contact_details():
    pipeline = IngestionPipeline(
        loader=StubLoader(
            [
                (
                    "Primary insured: Monica Grandy. Personal email user@example.com. "
                    "SSN 123-45-6789. Bank account 987654321. Card 4111 1111 1111 1111. "
                    "Call Acme Home Insurance at (800) 555-1212 or visit 200 Market Street, Los Angeles, CA."
                )
            ]
        ),
        vector_manager=StubVectorStore(),
        safety_guardrail=StubGuardrail(),
        chunk_size=1000,
    )

    pipeline.ingest_upload_from_file(
        household_id=9,
        entry_id="insurance-doc",
        file_bytes=b"fake-pdf",
        doc_type="warranty",
        session_id="demo-session",
    )

    chunk_text = pipeline.vector_manager.calls[0]["chunks"][0]["text"]
    assert "[EMAIL_ADDRESS]" in chunk_text
    assert "[US_SSN]" in chunk_text
    assert "[US_BANK_NUMBER]" in chunk_text
    assert "[CREDIT_CARD]" in chunk_text
    assert "Acme Home Insurance" in chunk_text
    assert "(800) 555-1212" in chunk_text
    assert "200 Market Street, Los Angeles, CA" in chunk_text


def test_ingest_upload_stops_between_pages_once_cancelled():
    redacted_pages: list[str] = []

    class RecordingGuardrail(StubGuardrail):
        def anonymize_input(self, text: str) -> dict:
            redacted_pages.append(text)
            return super().anonymize_input(text)

    pipeline = IngestionPipeline(
        loader=StubLoader(["page one", "page two", "page three"]),
        vector_manager=StubVectorStore(),
        safety_guardrail=RecordingGuardrail(),
    )

    with pytest.raises(IngestionCancelled):
        pipeline.ingest_upload_from_file(
            household_id=4,
            entry_id="manual",
            file_bytes=b"fake-pdf",
            doc_type="manual",
            should_cancel=lambda: len(redacted_pages) >= 1,
        )

    assert redacted_pages == ["page one"]
    assert pipeline.vector_manager.calls == []


def test_ingest_download_does_not_write_chunks_once_cancelled():
    pipeline = IngestionPipeline(
        loader=StubLoader(["page one"]),
        vector_manager=StubVectorStore(),
        safety_guardrail=StubGuardrail(),
    )

    with pytest.raises(IngestionCancelled):
        pipeline.ingest_download_from_url(
            household_id=4,
            entry_id="manual",
            url="https://example.com/manual.pdf",
            doc_type="manual",
            should_cancel=lambda: True,
        )

    assert pipeline.vector_manager.calls == []


@pytest.mark.parametrize("ingest", ["upload", "download"])
def test_a_pdf_without_any_text_is_rejected_before_indexing(ingest):
    vector_store = StubVectorStore()
    pipeline = IngestionPipeline(
        loader=StubLoader(["", "   \n", ""]),
        vector_manager=vector_store,
        safety_guardrail=StubGuardrail(),
    )

    with pytest.raises(DocumentLoadError, match="no readable text") as exc_info:
        if ingest == "upload":
            pipeline.ingest_upload_from_file(4, "scan", b"fake-pdf", "manual", "s")
        else:
            pipeline.ingest_download_from_url(4, "scan", "https://example.com/scan.pdf", "manual", "s")

    assert exc_info.value.code == "no_text"
    assert vector_store.calls == []


def test_blank_pages_in_a_readable_pdf_do_not_become_chunks():
    vector_store = StubVectorStore()
    pipeline = IngestionPipeline(
        loader=StubLoader(["Clean the filter monthly.", "", "Run hot water first."]),
        vector_manager=vector_store,
        safety_guardrail=StubGuardrail(),
    )

    pipeline.ingest_upload_from_file(4, "manual", b"fake-pdf", "manual", "s")

    assert [(chunk["page"], chunk["text"]) for chunk in vector_store.calls[0]["chunks"]] == [
        (1, "Clean the filter monthly."),
        (3, "Run hot water first."),
    ]


@pytest.mark.parametrize("result", [{"status": "Error", "text": "secret@example.com"},
                                    {"text": "unverified output"}, {"status": "Success", "text": None}])
@pytest.mark.parametrize("source", ["upload", "download"])
def test_redaction_failure_never_indexes_raw_text(result, source):
    class FailedGuardrail:
        def anonymize_input(self, _text):
            return result

    store = StubVectorStore()
    pipeline = IngestionPipeline(loader=StubLoader(["secret@example.com"]), vector_manager=store,
                                 safety_guardrail=FailedGuardrail())
    with pytest.raises(RuntimeError, match="redaction failed"):
        if source == "upload":
            pipeline.ingest_upload_from_file(household_id=1, entry_id="doc", file_bytes=b"pdf", doc_type="manual")
        else:
            pipeline.ingest_download_from_url(household_id=1, entry_id="doc", url="https://example.com/doc.pdf",
                                              doc_type="manual")
    assert store.calls == []
