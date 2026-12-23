"""Generated tools ship switched off: listed and run only for requests that carry the explicit header.

Everything is offline: httpx.AsyncClient.send is replaced, nothing reaches PandaDoc.
"""
import importlib
import json

import httpx
import pytest
from starlette.testclient import TestClient

from pandadoc_mcp import __main__ as entry
from pandadoc_mcp import explicit
from pandadoc_mcp.config import Settings
from pandadoc_mcp.server import _GENERATED_MODULES, build_app

OPEN = {explicit.HEADER: "1"}
CREDS = {"X-PandaDoc-Api-Key": "k"}
GEN = [importlib.import_module(f"pandadoc_mcp.{m}.generated") for m in _GENERATED_MODULES]
# registered tools: every class is served, minus what the vendor does not support
OPS = [
    op for g in GEN for op in g.OPS
    if op["cls"] in g.SERVED and op["name"] not in g.EXCLUDED and op["name"] not in g.NEVER_SERVED and not op.get("g")
]
OLD_TOOLS = {
    "pandadoc_list_templates", "pandadoc_create_document", "pandadoc_send_document", "pandadoc_list_documents",
    "pandadoc_get_document_status", "pandadoc_get_document_details", "pandadoc_get_template_details",
}


def _result(response):
    if response.headers["content-type"].startswith("text/event-stream"):
        data = [line[6:] for line in response.text.splitlines() if line.startswith("data: ")]
        return json.loads(data[-1])["result"]
    return response.json()["result"]


def _patch(monkeypatch, sent):
    async def send(client, request, **kw):
        sent.append(request)
        return httpx.Response(200, json={"results": []}, request=request)

    monkeypatch.setattr(httpx.AsyncClient, "send", send)


def _client(app, sent):
    client = TestClient(app)

    def call(method, params=None, headers=None):
        r = client.post(
            "/mcp",
            json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}},
            headers={"Accept": "application/json, text/event-stream", **CREDS, **(headers or {})},
        )
        assert r.status_code == 200, r.text
        return _result(r)

    call.sent = sent
    return client, call


@pytest.fixture
def rpc(monkeypatch):
    sent = []
    _patch(monkeypatch, sent)
    client, call = _client(build_app(Settings(), check_grant=explicit.opened), sent)
    with client:
        yield call


@pytest.fixture
def before(monkeypatch):
    """The same server as it was before the switch: built without check_grant."""
    _patch(monkeypatch, [])
    client, call = _client(build_app(Settings()), [])
    with client:
        yield {t["name"]: t for t in call("tools/list")["tools"]}


def tools(result):
    return {t["name"]: t for t in result["tools"]}


def _served(cls):
    return [op["name"] for op in OPS if op["cls"] == cls]


def _args(op):
    vals = {"string": "v1", "integer": 7, "number": 1.5, "boolean": True, "object": {}}
    args = {p["py"]: ([vals.get(p["item"], "v1")] if p["type"] == "array" else p["enum"][0] if p.get("enum") else vals.get(p["type"], "v1"))
            for p in op["params"] if p["req"]}
    if op.get("body") and op["body"].get("req"):
        args["body"] = {}
    return args


def test_listed_only_with_the_header(rpc, before):
    plain = tools(rpc("tools/list"))
    opened = tools(rpc("tools/list", headers=OPEN))
    assert plain == before  # without the header: exactly the tools there were before, listed identically
    assert set(plain) == OLD_TOOLS
    new = set(opened) - set(plain)
    assert new == {op["name"] for op in OPS} and {op["cls"] for op in OPS} == {"read", "restricted_read", "write", "high_risk"}
    assert all(opened[n]["_meta"][explicit.MARK] is True for n in new)
    assert {n: opened[n] for n in plain} == plain
    assert set(tools(rpc("tools/list"))) == set(plain)


def test_old_tools_still_listed_without_the_header(rpc):
    assert set(tools(rpc("tools/list"))) == OLD_TOOLS


def test_excluded_tools_are_never_listed(rpc):
    excluded = {n for g in GEN for n in g.EXCLUDED}
    assert excluded
    assert not excluded & set(tools(rpc("tools/list", headers=OPEN)))


def test_secret_tools_are_listed_and_say_so(rpc):
    opened = tools(rpc("tools/list", headers=OPEN))
    secret = {n for g in GEN for n in g.SECRET_TOOLS}
    assert secret and secret <= set(opened)
    for n in secret:
        assert "Returns a password / secret in plain text." in opened[n]["description"]


@pytest.mark.parametrize("cls", ["read", "restricted_read", "write", "high_risk"])
def test_a_new_tool_is_refused_without_the_header(rpc, cls):
    names = _served(cls)
    assert names
    unknown = rpc("tools/call", {"name": "pandadoc_no_such_tool", "arguments": {}})
    for name in names:
        op = next(o for o in OPS if o["name"] == name)
        refused = rpc("tools/call", {"name": name, "arguments": _args(op)})
        assert refused["isError"] and "Unknown tool" in refused["content"][0]["text"]
        assert refused["content"][0]["text"].replace(name, "X") == unknown["content"][0]["text"].replace("pandadoc_no_such_tool", "X")
    assert not rpc.sent  # nothing went to the vendor


def test_a_new_tool_runs_with_the_header(rpc):
    op = next(o for o in OPS if o["cls"] == "read")
    result = rpc("tools/call", {"name": op["name"], "arguments": _args(op)}, OPEN)
    assert not result.get("isError"), result
    assert len(rpc.sent) == 1


@pytest.mark.parametrize("cls", ["write", "high_risk", "restricted_read"])
def test_the_header_opens_writes_and_restricted_reads(rpc, cls):
    op = next(o for o in OPS if o["cls"] == cls and not o.get("g"))
    assert "confirm" not in {p["py"] for p in op["params"]}
    result = rpc("tools/call", {"name": op["name"], "arguments": _args(op)}, OPEN)
    assert "Unknown tool" not in json.dumps(result)
    assert len(rpc.sent) == 1


def test_production_entry_passes_the_gate(monkeypatch):
    seen = {}

    class S:
        mcp_http_host = "127.0.0.1"
        mcp_http_port = 1

    def fake(settings, check_grant=None):
        seen["check_grant"] = check_grant
        return object()

    monkeypatch.setattr(entry, "get_settings", lambda: S())
    monkeypatch.setattr(entry, "build_app", fake)
    monkeypatch.setattr("uvicorn.run", lambda *a, **k: None)
    entry.main()
    assert seen["check_grant"] is explicit.opened
