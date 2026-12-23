"""Offline tests for spec-generated tools: one parametrized case per operation (in-process mock transport, no respx dependency).

Checks method, URL path, query params, request body, grant/confirm gating, _meta/annotations by class,
response trimming and the error envelope. No network, no credentials.
"""
import json
from urllib.parse import quote

import httpx
import pytest
try:
    from mcp.server.fastmcp import FastMCP
    _V1 = True
except ImportError:  # standalone fastmcp>=2 (async registry accessors)
    from fastmcp import FastMCP
    _V1 = False

from pandadoc_mcp.gen_document_components import generated as G
from pandadoc_mcp.gen_document_components.generated_ops import OPS
from pandadoc_mcp import middleware as _mw
from pandadoc_mcp.client import GeneratedClient
from pandadoc_mcp.config import Settings

_mw._api_key_var.set('k')  # request-scoped credential the adapter reads


class _Calls(list):
    @property
    def last(self):
        return self[-1]


class _Route:
    def __init__(self, method, path):
        self.method, self.path, self.response, self.calls = method, path, None, _Calls()

    def mock(self, return_value):
        self.response = return_value
        return self

    @property
    def call_count(self):
        return len(self.calls)

    def matches(self, req):
        return (self.method is None or req.method == self.method) and (self.path is None or req.url.path == self.path)


class _MockTransport:
    """Patches httpx.AsyncClient.send so every client (including shared module-level ones) hits the routes."""

    def __init__(self, assert_all_called=True):
        self.routes, self.assert_all_called = [], assert_all_called

    def route(self, method=None, path=None):
        r = _Route(method, path)
        self.routes.append(r)
        return r

    def __enter__(self):
        mock = self

        async def send(client, request, **kw):
            await request.aread()
            for m_, p_, j_ in EXTRA:
                if request.method == m_ and request.url.path == p_:
                    return httpx.Response(200, json=j_, request=request)
            for r in mock.routes:
                if r.matches(request):
                    r.calls.append(type("Call", (), {"request": request}))
                    resp = r.response
                    return httpx.Response(resp.status_code, content=resp.content, headers=resp.headers, request=request)
            raise AssertionError(f"unmocked request {request.method} {request.url}")

        self._orig = httpx.AsyncClient.send
        httpx.AsyncClient.send = send
        return self

    def __exit__(self, *a):
        httpx.AsyncClient.send = self._orig
        if a[0] is None and self.assert_all_called:
            assert all(r.calls for r in self.routes), "a mocked route was not called"


class respx:  # minimal stand-in used below
    mock = staticmethod(lambda assert_all_called=True: _MockTransport(assert_all_called))


@pytest.fixture(autouse=True)
def _no_sleep(monkeypatch):
    """Vendor clients may back off and retry on 429/5xx; keep the offline tests instant."""
    import asyncio

    async def _fast(*a, **k):
        return None

    monkeypatch.setattr(asyncio, "sleep", _fast)


FACTORY = (lambda: GeneratedClient(Settings()))
EXTRA = []  # auth/token calls a vendor client makes before each request
EXPECT = (lambda p: p)
BY = {o["name"]: o for o in OPS if o["name"] not in G.EXCLUDED}
CHANGING = ("write", "high_risk")


def _val(p):
    t = p["type"]
    if t == "array":
        if p.get("enum"):
            return [p["enum"][0]]
        return {"string": ["a", "b"], "integer": [1, 2], "number": [1.5], "boolean": [True]}.get(p["item"], [{"k": "v"}])
    if p.get("enum"):
        return p["enum"][0]
    return {"string": "v1", "integer": 7, "number": 1.5, "boolean": True, "object": {"k": "v"}}[t]


def _body(op):
    k = op["body"]["kind"]
    return "<x/>" if k == "text" else {"k": "v"}


def _args(op):
    a = {p["py"]: _val(p) for p in op["params"]}
    if op["body"]:
        a["body"] = _body(op)
    return a


_GRANT = {"fn": lambda n: True}
_APP = FastMCP("t")
G.register(_APP, FACTORY, check_grant=lambda n: _GRANT["fn"](n), served=("read", "restricted_read", "write", "high_risk"))


def _app(grant=lambda n: True):
    """One shared app (registering hundreds of tools is slow); the grant policy is swapped per test."""
    _GRANT["fn"] = grant if grant is not None else (lambda n: False)
    return _APP


async def _get_tool(app, name):
    return app._tool_manager.get_tool(name) if _V1 else await app.get_tool(name)


async def _names(app):
    return [t.name for t in (app._tool_manager.list_tools() if _V1 else await app.list_tools())]


def _ann_get(tool, camel):
    a = tool.annotations
    snake = "".join("_" + c.lower() if c.isupper() else c for c in camel)
    return getattr(a, snake) if hasattr(a, snake) else getattr(a, camel, None)


def _text(res):
    content = getattr(res, "content", None) or (res[0] if isinstance(res, tuple) else res)
    return "\n".join(getattr(c, "text", str(c)) for c in content)


def _expected_path(op):
    path = op["path"]
    for p in op["params"]:
        if p["loc"] == "path":
            path = path.replace("{" + p["wire"] + "}", quote(str(_val(p)), safe="/" if p.get("slash") else ""))
    return EXPECT(path)


@pytest.mark.asyncio
@pytest.mark.parametrize("name", sorted(BY))
async def test_tool(name):
    op = BY[name]
    app = _app()
    with respx.mock(assert_all_called=True) as mock:
        route = mock.route(method=op["method"], path=_expected_path(op)).mock(
            return_value=httpx.Response(200, json={"a": [1], "b": None, "c": "", "d": {}}))
        out = _text(await app.call_tool(name, _args(op)))
        req = route.calls.last.request
    assert req.method == op["method"]
    assert req.url.path == _expected_path(op)
    for p in op["params"]:
        if p["loc"] == "header":
            assert req.headers[p["wire"]] == str(_val(p)), p["wire"]
            continue
        if p["loc"] != "query" or p.get("local"):
            assert not (p.get("local") and p["wire"] in req.url.params), p["wire"]
            continue
        v = _val(p)
        if isinstance(v, dict):  # deepObject: {"k": "v"} -> wire[k]=v, never a Python repr
            assert req.url.params.get_list(f'{p["wire"]}[k]') == ["v"], (p["wire"], str(req.url))
            assert p["wire"] not in req.url.params, p["wire"]
            continue
        got = req.url.params.get_list(p["wire"])
        if isinstance(v, list):
            sv = ["true" if x is True else "false" if x is False else str(x) for x in v]
            want = [",".join(sv)] if p.get("csv") else sv
        elif isinstance(v, bool):
            want = ["true" if v else "false"]
        else:
            want = [str(v)]
        assert got == want, (p["wire"], got, want)
    if op["body"]:
        b = _body(op)
        if op["body"]["kind"] == "json":
            assert json.loads(req.content) == b
        elif op["body"]["kind"] == "multipart":
            assert b"multipart/form-data" in req.headers["content-type"].encode() and b'name="k"' in req.content
        elif op["body"]["kind"] == "form":
            assert dict(httpx.QueryParams(req.content.decode())) == {"k": "v"}
        else:
            assert req.content == b.encode()
    else:
        assert not req.content
    assert json.loads(out) == {"a": [1]}  # nulls / empty values trimmed


@pytest.mark.asyncio
@pytest.mark.parametrize("name", sorted(BY))
async def test_gating_and_meta(name):
    op = BY[name]
    app = _app(grant=None)
    tool = await _get_tool(app, name)
    assert "[not yet tested with a live account]" in tool.description
    gated = True
    assert tool.meta["requiresExplicitGrant"] is gated
    assert _ann_get(tool, "readOnlyHint") is (op["cls"] in ("read", "restricted_read"))
    if op["method"] == "DELETE":
        assert _ann_get(tool, "destructiveHint") is True
    if not gated:
        return
    with respx.mock(assert_all_called=False) as mock:
        route = mock.route().mock(return_value=httpx.Response(200, json={}))
        assert "unauthorized" in _text(await app.call_tool(name, _args(op)))
        app2 = _app(grant=lambda n: n == name)
        assert "confirm" not in tool.parameters["properties"]
        # grant for a different tool must not unlock this one
        app3 = _app(grant=lambda n: n != name)
        assert "unauthorized" in _text(await app3.call_tool(name, _args(op)))
        assert route.call_count == 0


@pytest.mark.asyncio
@pytest.mark.parametrize("name", sorted(BY))
async def test_error_envelope(name):
    op = BY[name]
    app = _app()
    for status, code in ((404, "not_found"), (429, "rate_limited"), (500, "upstream_error")):
        with respx.mock() as mock:
            mock.route(method=op["method"], path=_expected_path(op)).mock(
                return_value=httpx.Response(status, json={"message": "boom"}))
            data = json.loads(_text(await app.call_tool(name, _args(op))))
        assert data["error"]["code"] == code and data["error"]["http_status"] == status
        if op["cls"] in CHANGING:
            assert data["error"]["retryable"] is (status == 429)  # a change is retryable only when it was not carried out
            if status == 500:
                assert "may already have been carried out" in data["error"]["message"]
            if status == 429:
                assert "Nothing was changed" in data["error"]["message"]
        else:
            assert data["error"]["retryable"] is (status != 404)


@pytest.mark.asyncio
@pytest.mark.parametrize("exc_cls", [httpx.ConnectError, httpx.ReadTimeout])
async def test_network_error_returns_envelope(monkeypatch, exc_cls):
    """Network errors / timeouts never surface as a bare ToolError: upstream_error envelope, writes never retryable."""
    app = _app()

    async def boom(client, request, **kw):
        raise exc_cls("boom", request=request)

    monkeypatch.setattr(httpx.AsyncClient, "send", boom)
    seen = set()
    for op in OPS:
        write = op["cls"] in ("write", "high_risk")
        if write in seen or (write is False and op["method"] != "GET" and not False):
            continue
        seen.add(write)
        data = json.loads(_text(await app.call_tool(op["name"], _args(op))))
        assert data["error"]["code"] == "upstream_error"
        assert data["error"]["retryable"] is (not write)
    assert seen == {True, False}


@pytest.mark.asyncio
async def test_registry_complete_and_unique():
    app = _app()
    names = await _names(app)
    assert len(OPS) == len(BY) + len(G.EXCLUDED)
    assert set(BY) <= set(names)
    assert not set(G.EXCLUDED) & set(names)


def test_slim_caps():
    big = {"items": [{"id": i, "v": None} for i in range(200)], "s": "x" * 5000}
    out = json.loads(G.render(big))
    assert len(out["items"]) == G.MAX_ITEMS + 1 and "_truncated" in out["items"][-1]
    assert len(out["s"]) <= G.MAX_STR + 1
    huge = {"k%d" % i: "y" * 500 for i in range(200)}
    assert json.loads(G.render(huge))["truncated"] is True


@pytest.mark.asyncio
async def test_path_param_injection_rejected():
    cand = [(o, p) for o in OPS if o["cls"] == "read" for p in o["params"]
            if p["loc"] == "path" and p["type"] == "string" and not p.get("enum")]
    if not cand:
        pytest.skip("no string path parameters")
    op, pp = cand[0]
    app = _app()
    a = _args(op)
    a[pp["py"]] = "../x"
    with respx.mock(assert_all_called=False) as mock:
        route = mock.route().mock(return_value=httpx.Response(200, json={}))
        assert "invalid_argument" in _text(await app.call_tool(op["name"], a))
        assert route.call_count == 0


@pytest.mark.asyncio
async def test_default_registration_hides_gated_tools():
    app = FastMCP("t")
    G.register(app, FACTORY)  # no grant gate -> nothing generated is visible (reads included)
    names = set(await _names(app))
    assert names == set()


def test_every_operation_is_classified_and_served_or_excluded():
    assert {o["cls"] for o in OPS} <= {"read", "restricted_read", "write", "high_risk"}
    for o in OPS:
        if o["method"] != "GET":
            assert o["cls"] in CHANGING, o["name"]  # no change is ever served as a read
        if o["method"] == "DELETE":
            assert o["cls"] == "high_risk", o["name"]
    assert set(G.EXCLUDED) <= {o["name"] for o in OPS} and all(G.EXCLUDED.values())
    assert not G.NEVER_SERVED


@pytest.mark.asyncio
async def test_descriptions_state_effects_and_untested():
    app = _app()
    for name, op in BY.items():
        d = (await _get_tool(app, name)).description
        assert "[not yet tested with a live account]" in d, name
        if op["cls"] in CHANGING:
            assert G.EFFECTS.get(name) and G.EFFECTS[name] in d, name
            if op["method"] == "DELETE":
                assert "recover" in d or "again" in d or "kept" in d, name
    assert "Not recoverable" in (await _get_tool(app, "pandadoc_delete_document_section")).description


@pytest.mark.asyncio
async def test_no_secret_tool_and_no_secret_leaks():
    """No tool here returns a secret in plain text; links and credentials are stripped from every answer."""
    for o in OPS:
        assert not o["summary"].startswith("Returns a password / secret in plain text"), o["name"]
    app = _app()
    leaky = {"id": "r1", "shared_link": "https://app.pandadoc.com/s/SECRET1", "download_url": "https://x/f?sig=SECRET2",
             "access_token": "SECRET3", "recipients": [{"email": "a@b.c", "shared_link": "SECRET4", "signing_link": "SECRET5"}],
             "Api_Key": "SECRET6", "ok": "kept"}
    for name in ("pandadoc_get_document_settings", "pandadoc_create_document_recipient", "pandadoc_details_document_attachment"):
        op = BY[name]
        with respx.mock(assert_all_called=False) as mock:
            mock.route().mock(return_value=httpx.Response(200, json=leaky))
            out = _text(await app.call_tool(name, _args(op)))
        assert "SECRET" not in out and "kept" in out, name


@pytest.mark.asyncio
async def test_secret_field_cannot_be_reached_through_params():
    """No parameter of any tool filters, sorts or selects by a withheld field."""
    for op in BY.values():
        for p in op["params"]:
            assert not G.DROP_PATTERN.search(p["wire"]), (op["name"], p["wire"])
            if p["loc"] == "query":
                assert p["wire"] not in G.DROP_FIELDS


@pytest.mark.asyncio
async def test_excluded_download_is_not_listed_or_callable():
    app = _app()
    assert "pandadoc_download_document_attachment" not in await _names(app)
    with pytest.raises(Exception):
        await app.call_tool("pandadoc_download_document_attachment", {"document_id": "d", "attachment_id": "a"})
    assert "pandadoc_download_document_attachment" in G.EXCLUDED


@pytest.mark.asyncio
async def test_pagination_hint_on_truncated_list():
    app = _app()
    op = BY["pandadoc_list_document_audit_trail"]
    rows = {"results": [{"id": i, "action": "view"} for i in range(120)]}
    with respx.mock() as mock:
        mock.route(method="GET", path=_expected_path(op)).mock(return_value=httpx.Response(200, json=rows))
        out = _text(await app.call_tool(op["name"], _args(op)))
    assert "limit=50 or less and use offset" in out
    # a list without a paging parameter says so
    op = BY["pandadoc_list_document_sections"]
    with respx.mock() as mock:
        mock.route(method="GET", path=_expected_path(op)).mock(return_value=httpx.Response(200, json=rows))
        out = _text(await app.call_tool(op["name"], _args(op)))
    assert "no paging parameter" in out


@pytest.mark.asyncio
async def test_write_is_sent_once_with_unknown_outcome_wording():
    name = "pandadoc_create_manual_reminder"
    op = BY[name]
    app = _app()
    for status in (500, 503):
        with respx.mock() as mock:
            route = mock.route(method="POST", path=_expected_path(op)).mock(return_value=httpx.Response(status, json={"message": "x"}))
            data = json.loads(_text(await app.call_tool(name, _args(op))))
            assert route.call_count == 1  # never replayed
        assert data["error"]["retryable"] is False and "may already have been carried out" in data["error"]["message"]
    # a redirect is not followed and reads as unknown
    with respx.mock() as mock:
        route = mock.route(method="POST", path=_expected_path(op)).mock(
            return_value=httpx.Response(302, headers={"location": "https://evil.example/x"}))
        data = json.loads(_text(await app.call_tool(name, _args(op))))
        assert route.call_count == 1
    assert data["error"]["retryable"] is False and "may already have been carried out" in data["error"]["message"]


def test_annotations_by_class():
    for name, op in BY.items():
        a = G._ann(op)
        assert a.readOnlyHint is (op["cls"] not in CHANGING), name
        if op["cls"] in CHANGING:
            assert a.destructiveHint is (op["method"] == "DELETE" or op["cls"] == "high_risk" or name in G.OVERWRITES or op["method"] in ("PUT", "PATCH")) or name in G.ADDITIVE
        else:
            assert a.destructiveHint is False


# End-to-end grant gate: the real server, with and without the explicit header.
_NAMES = sorted(BY)


def _rpc(monkeypatch, headers_extra):
    from starlette.testclient import TestClient
    from pandadoc_mcp import explicit
    from pandadoc_mcp.server import build_app

    async def send(client, request, **kw):
        return httpx.Response(200, json={"results": []}, request=request)

    monkeypatch.setattr(httpx.AsyncClient, "send", send)
    client = TestClient(build_app(Settings(), check_grant=explicit.opened))

    def call(method, params=None):
        r = client.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}},
                        headers={"Accept": "application/json, text/event-stream", "X-PandaDoc-Api-Key": "k", **headers_extra})
        assert r.status_code == 200, r.text
        if r.headers["content-type"].startswith("text/event-stream"):
            data = [line[6:] for line in r.text.splitlines() if line.startswith("data: ")]
            return json.loads(data[-1])["result"]
        return r.json()["result"]

    return client, call


def test_header_gate_hides_and_refuses(monkeypatch):
    from pandadoc_mcp import explicit
    client, call = _rpc(monkeypatch, {})
    with client:
        listed = {t["name"] for t in call("tools/list")["tools"]}
        assert not listed & set(_NAMES)
        real = call("tools/call", {"name": "pandadoc_list_document_sections", "arguments": {"document_id": "d"}})
        none = call("tools/call", {"name": "pandadoc_no_such_tool_xyz", "arguments": {}})
        assert real["isError"] and none["isError"]
        assert real["content"][0]["text"].replace("pandadoc_list_document_sections", "X") == none["content"][0]["text"].replace("pandadoc_no_such_tool_xyz", "X")
    client, call = _rpc(monkeypatch, {explicit.HEADER: "1"})
    with client:
        tools = {t["name"]: t for t in call("tools/list")["tools"]}
        assert set(_NAMES) <= set(tools)
        assert all(tools[n]["_meta"]["requiresExplicitGrant"] is True for n in _NAMES)
        assert "pandadoc_download_document_attachment" not in tools
