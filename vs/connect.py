"""Access keys, and the MCP address that AI tools use with one."""
import contextlib
import hashlib
import secrets
from datetime import datetime

import httpx
from fastapi import FastAPI
from pydantic import BaseModel, Field, StringConstraints
from starlette.responses import JSONResponse
from starlette.routing import Route
from typing import Annotated

from vs.mcp_server import build
from vs.store import Store


class KeyIn(BaseModel):
    name: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=60)]


def _digest(key: str) -> str:
    return hashlib.sha256(key.encode()).hexdigest()  # keys are long and random, so no slow hash is needed


class Guard:
    """Lets a request through to the MCP server only with a key that has not been revoked."""

    def __init__(self, inner, store: Store):
        self.inner, self.store = inner, store

    async def __call__(self, scope, receive, send):
        sent = dict(scope["headers"]).get(b"authorization", b"").decode("latin-1")
        kind, _, key = sent.partition(" ")
        if kind.lower() != "bearer" or not key or not self.store.use_key(_digest(key), datetime.now()):
            refused = JSONResponse({"detail": "A key from the Connect tab is needed."}, 401, {"WWW-Authenticate": "Bearer"})
            return await refused(scope, receive, send)
        await self.inner(scope, receive, send)


def add_connect_routes(app: FastAPI, store: Store, own: httpx.Client) -> contextlib.AbstractAsyncContextManager:
    """Adds /keys and /mcp; returns what the app has to keep running for /mcp to answer."""
    server = build(own)  # its tools ask this app over HTTP, from a thread of their own
    served = server.streamable_http_app(stateless_http=True, json_response=True)
    app.router.routes.append(Route("/mcp", Guard(served.routes[0].app, store)))

    @app.get("/keys")
    async def keys():
        return {"keys": store.keys()}

    @app.post("/keys")
    async def add(body: KeyIn):
        key = f"vs_{secrets.token_urlsafe(32)}"
        return {"id": store.add_key(body.name, _digest(key), key[:7], datetime.now()), "key": key}  # shown this once

    @app.delete("/keys/{key_id}")
    async def revoke(key_id: int):
        store.remove_key(key_id)
        return {}

    return server.session_manager.run()
