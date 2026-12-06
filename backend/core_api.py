"""Standalone collaboration server: uvicorn backend.core_api:app --reload.

No AI clients, workflow imports, ingestion workers, or model credentials required.
The legacy backend.api app also includes these routes alongside documents/RAG.
"""
from contextlib import asynccontextmanager

from fastapi import FastAPI

from backend.config import settings
from backend.core.routes import router
from backend.db import engine
from backend.middleware import TrustedHostGuard
from backend.migrations import upgrade_database
from backend.agent_access.transport import agent_lifespan, attach_agent_interface


@asynccontextmanager
async def lifespan(app: FastAPI):
    missing = [name for name in ("cognito_issuer", "cognito_jwks_url", "cognito_app_client_id")
               if not getattr(settings, name)]
    if missing:
        raise RuntimeError(f"Cognito configuration is incomplete: {', '.join(missing)}")
    upgrade_database(engine)
    async with agent_lifespan(app, engine):
        yield


app = FastAPI(
    title="HomeBuddy Core", version="1.0.0", lifespan=lifespan,
    **({"docs_url": None, "redoc_url": None, "openapi_url": None} if settings.is_production else {}),
)
app.add_middleware(TrustedHostGuard)
app.include_router(router)


@app.get("/health")
def health():
    return {"status": "ok"}


attach_agent_interface(app)
