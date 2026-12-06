"""Prove the standalone app boots and serves collaboration without any AI runtime."""
import os
from pathlib import Path
import subprocess
import sys


def test_core_starts_and_handles_todos_without_ai_imports_or_credentials(tmp_path):
    code = '''
import importlib.abc
import sys

class NoAI(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        roots = ("openai", "langchain", "langchain_openai", "langchain_core", "langgraph", "langsmith",
                 "presidio_analyzer", "presidio_anonymizer", "spacy", "rag",
                 "backend.workflow", "backend.agents", "backend.ingestion", "backend.runtime")
        if any(fullname == root or fullname.startswith(root + ".") for root in roots):
            raise AssertionError("Core tried to import AI runtime: " + fullname)

sys.meta_path.insert(0, NoAI())
from fastapi.testclient import TestClient
from backend import core_api
from backend.auth import AuthenticatedIdentity, get_current_identity
from backend.config import settings
from backend.db import SessionLocal
from backend.services.identity import get_or_create_user
assert not settings.openai_key
identity = AuthenticatedIdentity(subject="standalone", email="standalone@example.com", email_verified=True)
core_api.app.dependency_overrides[get_current_identity] = lambda: identity
with TestClient(core_api.app) as client:
    assert client.get("/health").status_code == 200
    with SessionLocal() as session:
        get_or_create_user(session, identity, create_if_missing=True)
    hid = client.post("/v1/households", json={"name": "Home"}).json()["id"]
    base = f"/v1/households/{hid}/lists"
    lid = client.post(base, json={"name": "Jobs"}).json()["id"]
    path = f"{base}/{lid}/items"
    created = client.post(path, json={"title": "Replace filter"})
    assert created.status_code == 201, created.text
    item = created.json()
    done = client.patch(f"{path}/{item['id']}", json={"version": 1, "completed": True})
    assert done.status_code == 200 and done.json()["completed"]
    connection = client.post(f"/v1/households/{hid}/agent-connections", json={"scopes": ["lists:read", "documents:read"]})
    assert connection.status_code == 201, connection.text
    headers = {"Authorization": "Bearer " + connection.json()["token"]}
    assert client.post("/agent/v1/tools/list_lists", json={}, headers=headers).json()["lists"][0]["id"] == lid
    assert client.post("/agent/v1/tools/search_documents", json={"query": "filter"}, headers=headers).json()["matches"] == []
'''
    env = {**os.environ, "DATABASE_URL": f"sqlite:///{tmp_path / 'runtime.db'}",
           "OPENAI_API_KEY": "", "OPENAI_KEY": ""}
    result = subprocess.run([sys.executable, "-c", code], env=env,
                            cwd=Path(__file__).resolve().parents[2], capture_output=True, text=True, timeout=30)
    assert result.returncode == 0, result.stdout + result.stderr
