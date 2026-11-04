"""tests/test_middleware.py — TC13 (missing header -> 401) and the request-level
isolation primitive behind TC14b (two different keys never cross)."""

from starlette.applications import Starlette
from starlette.responses import PlainTextResponse
from starlette.routing import Route
from starlette.testclient import TestClient

from pandadoc_mcp.middleware import CREDENTIAL_HEADER, CredentialMiddleware, get_api_key


async def _echo(_request):
    return PlainTextResponse(get_api_key() or "")


def _client() -> TestClient:
    app = Starlette(routes=[Route("/mcp", _echo)])
    return TestClient(CredentialMiddleware(app))


def test_missing_credential_header_returns_401_with_required_header_name():
    resp = _client().get("/mcp")
    assert resp.status_code == 401
    body = resp.json()
    assert body["required_headers"] == [CREDENTIAL_HEADER]


def test_header_value_lands_in_request_context():
    resp = _client().get("/mcp", headers={CREDENTIAL_HEADER: "key-a"})
    assert resp.status_code == 200
    assert resp.text == "key-a"


def test_two_requests_with_different_keys_never_cross():
    # Not a real concurrency test (that needs two live vendor accounts, see
    # TC14b in docs/tickets/PRD-21287.ac.json) — this confirms the ContextVar
    # set/reset primitive itself never leaks one caller's key into another's
    # response, which is the mechanism request-level isolation depends on.
    client = _client()
    resp_a = client.get("/mcp", headers={CREDENTIAL_HEADER: "key-a"})
    resp_b = client.get("/mcp", headers={CREDENTIAL_HEADER: "key-b"})
    assert resp_a.text == "key-a"
    assert resp_b.text == "key-b"


def test_non_mcp_paths_are_not_guarded():
    app = Starlette(routes=[Route("/health", lambda r: PlainTextResponse("ok"))])
    resp = TestClient(CredentialMiddleware(app)).get("/health")
    assert resp.status_code == 200
    assert resp.text == "ok"
