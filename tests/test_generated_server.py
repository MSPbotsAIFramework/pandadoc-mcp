"""Wiring tests for the spec-generated tools on the real server object: default-off, grant gating,
API-key header from the request context, write retry rules."""

import importlib
import json

import httpx
import pytest

from pandadoc_mcp import client as client_module
from pandadoc_mcp.config import Settings
from pandadoc_mcp.middleware import _api_key_var
from pandadoc_mcp.server import _GENERATED_MODULES, create_mcp_server


@pytest.fixture(autouse=True)
def _key():
    tok = _api_key_var.set("key-1")
    yield
    _api_key_var.reset(tok)


def _patch(monkeypatch, handler):
    real = httpx.AsyncClient

    def factory(*a, **kw):
        kw["transport"] = httpx.MockTransport(handler)
        return real(*a, **kw)

    monkeypatch.setattr(client_module.httpx, "AsyncClient", factory)

    async def _no_sleep(*_a, **_k):
        return None

    monkeypatch.setattr(client_module.asyncio, "sleep", _no_sleep)


def _all_classes(check_grant):
    """A server with every generated class registered."""
    from mcp.server.fastmcp import FastMCP

    from pandadoc_mcp.client import GeneratedClient

    mcp = FastMCP("t")
    for mod in _GENERATED_MODULES:
        importlib.import_module(f"pandadoc_mcp.{mod}.generated").register(
            mcp, lambda: GeneratedClient(Settings()), check_grant=check_grant,
            served=("read", "restricted_read", "write", "high_risk"),
        )
    return mcp


async def _call(mcp, name, args):
    res = await mcp.call_tool(name, args)
    content = res[0] if isinstance(res, tuple) else res
    return json.loads(content[0].text)


@pytest.mark.asyncio
async def test_default_registers_no_generated_tool_and_grant_registers_all():
    base = {t.name for t in await create_mcp_server(Settings()).list_tools()}
    granted = await create_mcp_server(Settings(), check_grant=lambda n: True).list_tools()
    gen = [t for t in granted if t.name not in base]
    gens = [importlib.import_module(f"pandadoc_mcp.{m}.generated") for m in _GENERATED_MODULES]
    expected = {
        op["name"] for g in gens for op in g.OPS
        if op["cls"] in g.SERVED and op["name"] not in g.EXCLUDED and op["name"] not in g.NEVER_SERVED
    }
    assert {t.name for t in gen} == expected and len(expected) > 0
    assert {op["cls"] for g in gens for op in g.OPS if op["name"] in expected} == {"read", "restricted_read", "write", "high_risk"}
    assert all(t.meta["requiresExplicitGrant"] is True for t in gen)
    assert not any("confirm" in t.inputSchema.get("properties", {}) for t in gen)


@pytest.mark.asyncio
async def test_denied_grant_does_not_call_vendor(monkeypatch):
    calls = []
    _patch(monkeypatch, lambda r: calls.append(r) or httpx.Response(200, json={}))
    mcp = _all_classes(lambda n: False)
    out = await _call(mcp, "pandadoc_details_current_member", {})
    assert out["error"]["code"] == "unauthorized" and calls == []


@pytest.mark.asyncio
async def test_read_uses_origin_path_and_api_key_header(monkeypatch):
    seen = {}

    def handler(request):
        seen["url"], seen["auth"] = request.url, request.headers["authorization"]
        return httpx.Response(200, json={"user_id": "u", "note": None})

    _patch(monkeypatch, handler)
    mcp = create_mcp_server(Settings(), check_grant=lambda n: True)
    out = await _call(mcp, "pandadoc_list_document_folders", {})
    assert str(seen["url"]) == "https://api.pandadoc.com/public/v1/documents/folders"
    assert seen["auth"] == "API-Key key-1" and out == {"user_id": "u"}


@pytest.mark.asyncio
async def test_write_is_sent_once_without_confirm_and_not_replayed_after_5xx(monkeypatch):
    calls = []

    def handler(request):
        calls.append(request)
        return httpx.Response(503, json={"detail": "x"})

    _patch(monkeypatch, handler)
    mcp = _all_classes(lambda n: True)
    out = await _call(mcp, "pandadoc_send_document_full", {"document_id": "d1", "body": {"silent": True}})
    assert len(calls) == 1 and out["error"]["code"] == "upstream_error" and out["error"]["retryable"] is False
    assert "may already have been carried out" in out["error"]["message"]
    assert json.loads(calls[0].content) == {"silent": True}
    assert calls[0].url.path == "/public/v1/documents/d1/send" and calls[0].method == "POST"


@pytest.mark.asyncio
async def test_write_429_is_not_retried_and_read_is_retried_on_5xx(monkeypatch):
    seq = {"POST": [429, 200], "GET": [502, 200]}

    def handler(request):
        st = seq[request.method].pop(0)
        return httpx.Response(st, headers={"Retry-After": "0"}, json={"ok": 1} if st == 200 else {"detail": "x"})

    _patch(monkeypatch, handler)
    mcp = _all_classes(lambda n: True)
    out = await _call(mcp, "pandadoc_create_contact", {"body": {"email": "a@b.c"}})
    assert out["error"]["retryable"] is True and "Not carried out" in out["error"]["message"]
    assert seq["POST"] == [200]  # sent once
    assert "error" not in await _call(mcp, "pandadoc_list_notaries", {})
    assert seq["GET"] == []
