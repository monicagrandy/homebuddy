"""Private pre-provisioned bearer connections, over MCP and a narrow HTTP API.

This intentionally does not advertise OAuth discovery: private agent tokens are
minted in HomeBuddy after Cognito sign-in. Clients must accept a supplied bearer
token; OAuth-only clients are not supported by this first private connector.
"""
from contextlib import asynccontextmanager
import logging
import math
from typing import Any

from fastapi import APIRouter, FastAPI, HTTPException, Request
from fastapi.openapi.utils import get_openapi
from mcp.server.fastmcp import Context, FastMCP
from mcp.server.fastmcp.exceptions import ToolError
from mcp.server.transport_security import TransportSecuritySettings
from mcp.types import ToolAnnotations
from sqlalchemy.orm import sessionmaker
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import Headers, MutableHeaders
from starlette.responses import JSONResponse
from starlette.routing import Route

from backend.agent_access import service
from backend.agent_access.tools import TOOLS, UNTRUSTED, invoke
from backend.config import settings
from backend.rate_limit import limiter

logger = logging.getLogger(__name__)
MAX_BODY = 65536


def bearer(headers):
    values = headers.getlist("authorization")
    if len(values) != 1:
        return None
    scheme, _, value = values[0].partition(" ")
    return value if scheme.lower() == "bearer" else None


class AgentBoundary:
    def __init__(self, app, parent):
        self.app, self.parent = app, parent

    async def __call__(self, scope, receive, send):
        path = scope.get("path", "")
        protected = path.rstrip("/") == "/mcp" or path == "/agent/v1" or path.startswith("/agent/v1/")
        management = path.startswith("/v1/households/") and "/agent-connections" in path
        if scope["type"] != "http" or not (protected or management or path == "/agent/openapi.json"):
            return await self.app(scope, receive, send)

        async def private_send(message):
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                headers["Cache-Control"] = "no-store"
                headers["Referrer-Policy"] = "no-referrer"
            await send(message)

        if protected:
            headers = Headers(scope=scope)
            origin = headers.get("origin")
            if origin is not None and origin not in settings.agent_allowed_origins:
                return await JSONResponse({"detail": "Origin is not allowed."}, status_code=403)(scope, receive, private_send)
            try:
                def check():
                    with self.parent.state.agent_sessions() as session:
                        connection = service.authenticate(session, bearer(headers))
                        retry = limiter.check("agent", str(connection.user_id), per_minute=settings.agent_requests_per_minute)
                        if retry is not None:
                            raise HTTPException(429, "Too many agent requests. Try again shortly.",
                                headers={"Retry-After": str(max(1, math.ceil(retry)))})
                await run_in_threadpool(check)
            except HTTPException as exc:
                return await JSONResponse({"detail": exc.detail}, status_code=exc.status_code,
                    headers=exc.headers)(scope, receive, private_send)
            # Bound requests even when chunked transfer omits Content-Length.
            body = bytearray()
            while True:
                message = await receive()
                if message["type"] == "http.disconnect":
                    return
                body.extend(message.get("body", b""))
                if len(body) > MAX_BODY:
                    return await JSONResponse({"detail": "Agent request is too large."}, status_code=413)(scope, receive, private_send)
                if not message.get("more_body", False):
                    break
            delivered = False
            original_receive = receive

            async def buffered_receive():
                nonlocal delivered
                if not delivered:
                    delivered = True
                    return {"type": "http.request", "body": bytes(body), "more_body": False}
                return await original_receive()
            receive = buffered_receive
        await self.app(scope, receive, private_send)


def http_tool(name, model):
    def call(payload, request: Request):
        try:
            return invoke(request.app.state.agent_sessions, bearer(request.headers), name, payload)
        except HTTPException:
            raise
        except Exception as exc:
            logger.error("Agent tool failed: %s (%s)", name, type(exc).__name__)
            raise HTTPException(503, "The agent operation could not be completed. Retry with the same request_id.") from None
    call.__name__ = name
    call.__annotations__ = {"payload": model, "request": Request, "return": dict[str, Any]}
    return call


def mcp_tool(name, model, factory):
    async def call(payload, ctx):
        request = ctx.request_context.request
        if request is None:
            raise ToolError("Missing authenticated HTTP request.")
        try:
            return await run_in_threadpool(invoke, factory, bearer(request.headers), name, payload)
        except HTTPException as exc:
            raise ToolError(f"HTTP {exc.status_code}: {exc.detail}") from None
        except Exception as exc:
            logger.error("Agent MCP tool failed: %s (%s)", name, type(exc).__name__)
            raise ToolError("HomeBuddy could not complete the operation. Retry writes with the same request_id.") from None
    call.__name__ = name
    call.__annotations__ = {"payload": model, "ctx": Context, "return": dict[str, Any]}
    return call


@asynccontextmanager
async def agent_lifespan(app, engine):
    factory = sessionmaker(bind=engine, autoflush=False)
    app.state.agent_sessions = factory
    allowed_hosts = list(settings.allowed_hosts) or (["api.homebuddy.chat"] if settings.is_production else
        ["api.homebuddy.chat", "localhost:*", "127.0.0.1:*", "[::1]:*", "testserver"])
    server = FastMCP("HomeBuddy", instructions=UNTRUSTED + " Use connection_info first. Never guess a household or assignee. Supply arguments in the payload object. Every write requires a UUID request_id; reuse it on retries. Conflicts require reading current data and checking user intent. Agent credentials cannot manage members, connections, accounts, or original files.",
        stateless_http=True, json_response=True,
        transport_security=TransportSecuritySettings(allowed_hosts=allowed_hosts, allowed_origins=list(settings.agent_allowed_origins)))
    for name, spec in TOOLS.items():
        server.add_tool(mcp_tool(name, spec.model, factory), name=name, description=spec.description,
            structured_output=True,
            annotations=ToolAnnotations(readOnlyHint=not spec.write, destructiveHint=spec.destructive,
                                        idempotentHint=True, openWorldHint=False))
    app.state.agent_mcp_app = server.streamable_http_app()
    async with server.session_manager.run():
        yield


class MCPProxy:
    def __init__(self, parent):
        self.parent = parent

    async def __call__(self, scope, receive, send):
        await self.parent.state.agent_mcp_app(scope, receive, send)


def attach_agent_interface(app: FastAPI):
    from backend.agent_access.routes import router as management
    app.include_router(management)
    tools = APIRouter(prefix="/agent/v1", tags=["Private agent tools"])
    for name, spec in TOOLS.items():
        tools.add_api_route("/tools/" + name, http_tool(name, spec.model), methods=["POST"],
                            operation_id="agent_" + name, description=spec.description,
                            openapi_extra={"x-homebuddy-required-scope": spec.scope})
    app.include_router(tools)

    @app.get("/agent/openapi.json", include_in_schema=False)
    def agent_contract():
        schema = get_openapi(title="HomeBuddy private agent tools", version="1.0.0", routes=tools.routes,
                            description=UNTRUSTED + " Create a private connection in HomeBuddy and supply its token as an Authorization Bearer header. No OAuth discovery is provided. No token can be supplied in a URL.")
        schema.setdefault("components", {})["securitySchemes"] = {"AgentToken": {"type": "http", "scheme": "bearer"}}
        schema["security"] = [{"AgentToken": []}]
        schema["servers"] = [{"url": "https://api.homebuddy.chat"}]
        return JSONResponse(schema, headers={"Cache-Control": "no-store"})

    app.add_middleware(AgentBoundary, parent=app)
    # Route only /mcp to the SDK; don't shadow unrelated or future API routes.
    app.router.routes.append(Route("/mcp", endpoint=MCPProxy(app), methods=["GET", "POST", "DELETE"], name="agent-mcp"))
