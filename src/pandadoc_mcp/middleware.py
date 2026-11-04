"""Per-request PandaDoc credential handling (SOP §3).

The API key is read from the X-PandaDoc-Api-Key header on every /mcp request
and stored in a ContextVar for the lifetime of that request only. Python's
asyncio copies the context per task, so concurrent requests never see each
other's key (SOP §3.3/§3.4) — there is no global or module-level credential
state anywhere in this service.
"""

import contextvars

from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

CREDENTIAL_HEADER = "X-PandaDoc-Api-Key"

_api_key_var: contextvars.ContextVar[str | None] = contextvars.ContextVar(
    "pandadoc_api_key", default=None
)


def get_api_key() -> str | None:
    """The PandaDoc API key for the request currently being handled, if any."""
    return _api_key_var.get()


class CredentialMiddleware:
    """ASGI middleware guarding the MCP endpoint.

    Missing header -> 401 with the required header name, before the MCP
    handler runs. Present -> the key is set on the ContextVar for the
    duration of the request and reset in `finally`, regardless of outcome.
    """

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or not scope.get("path", "").startswith("/mcp"):
            await self.app(scope, receive, send)
            return

        request = Request(scope)
        # Starlette header lookup is case-insensitive.
        api_key = request.headers.get(CREDENTIAL_HEADER.lower())
        if not api_key:
            response = JSONResponse(
                {
                    "error": "missing_credentials",
                    "message": f"The {CREDENTIAL_HEADER} header is required.",
                    "required_headers": [CREDENTIAL_HEADER],
                },
                status_code=401,
            )
            await response(scope, receive, send)
            return

        token = _api_key_var.set(api_key)
        try:
            await self.app(scope, receive, send)
        finally:
            _api_key_var.reset(token)
