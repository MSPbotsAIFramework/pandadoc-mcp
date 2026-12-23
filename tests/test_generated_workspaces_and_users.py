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

from pandadoc_mcp.gen_workspaces_and_users import generated as G
from pandadoc_mcp.gen_workspaces_and_users.generated_ops import OPS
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
        assert "confirm" not in (await _get_tool(app2, name)).parameters["properties"]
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
        write = op["cls"] in ("write", "high_risk")
        assert data["error"]["retryable"] is (status == 429 if write else status != 404)
        if write and status == 500:
            assert "may already have been carried out" in data["error"]["message"]


@pytest.mark.asyncio
@pytest.mark.parametrize("exc_cls", [httpx.ConnectError, httpx.ReadTimeout])
async def test_network_error_returns_envelope(monkeypatch, exc_cls):
    """Network errors / timeouts never surface as a bare ToolError: upstream_error envelope, writes never retryable."""
    app = _app()

    async def boom(client, request, **kw):
        raise exc_cls("boom", request=request)

    monkeypatch.setattr(httpx.AsyncClient, "send", boom)
    seen = set()
    for op in BY.values():
        write = op["cls"] in ("write", "high_risk")
        if write in seen or (write is False and op["method"] != "GET" and not False):
            continue
        seen.add(write)
        data = json.loads(_text(await app.call_tool(op["name"], _args(op))))
        assert data["error"]["code"] == "upstream_error"
        assert data["error"]["retryable"] is (not write)
        if write:
            assert "may already have been carried out" in data["error"]["message"]
    assert seen == {True, False}


@pytest.mark.asyncio
async def test_registry_complete_and_unique():
    app = _app()
    names = await _names(app)
    assert len(OPS) == len(BY) + len(G.EXCLUDED)
    assert set(BY) <= set(names)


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


# ---- review additions -------------------------------------------------------------------------------------------

import importlib

from starlette.testclient import TestClient

from pandadoc_mcp import explicit
from pandadoc_mcp.server import build_app

SECRET_TOOLS = ["pandadoc_create_member_token", "pandadoc_create_api_key", "pandadoc_create_access_token"]


def _rpc(monkeypatch, handler):
    async def send(client, request, **kw):
        return handler(request)

    monkeypatch.setattr(httpx.AsyncClient, "send", send)
    client = TestClient(build_app(Settings(), check_grant=explicit.opened))

    def call(method, params=None, headers=None):
        r = client.post("/mcp", json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}},
                        headers={"Accept": "application/json, text/event-stream", "X-PandaDoc-Api-Key": "k", **(headers or {})})
        assert r.status_code == 200, r.text
        if r.headers["content-type"].startswith("text/event-stream"):
            data = [ln[6:] for ln in r.text.splitlines() if ln.startswith("data: ")]
            return json.loads(data[-1])["result"]
        return r.json()["result"]

    return client, call


def test_grant_gating_over_http(monkeypatch):
    sent = []

    def handler(req):
        sent.append(req)
        return httpx.Response(200, json={"results": []}, request=req)

    client, call = _rpc(monkeypatch, handler)
    with client:
        ours = set(BY)
        shown = {t["name"] for t in call("tools/list")["tools"]}
        assert not ours & shown
        opened = {t["name"]: t for t in call("tools/list", headers={explicit.HEADER: "1"})["tools"]}
        assert ours <= set(opened) and not set(G.EXCLUDED) & set(opened)
        assert all(opened[n]["_meta"]["requiresExplicitGrant"] is True for n in ours)
        gone = call("tools/call", {"name": "pandadoc_no_such_tool", "arguments": {}})
        for name in ("pandadoc_list_workspaces", "pandadoc_delete_contact"):
            args = {"contact_id": "c1"} if "contact" in name else {}
            res = call("tools/call", {"name": name, "arguments": args})
            assert res["isError"]
            assert res["content"][0]["text"] == gone["content"][0]["text"].replace("pandadoc_no_such_tool", name)
            assert not sent
        ok = call("tools/call", {"name": "pandadoc_list_workspaces", "arguments": {}}, headers={explicit.HEADER: "1"})
        assert not ok.get("isError") and sent


def test_classes_and_annotations():
    classes = {}
    for op in BY.values():
        classes.setdefault(op["cls"], []).append(op["name"])
    assert set(classes) <= {"read", "restricted_read", "write", "high_risk"}
    for name in ("pandadoc_list_contacts", "pandadoc_details_user", "pandadoc_list_recent_sms_opt_outs", "pandadoc_list_members"):
        assert BY[name]["cls"] == "restricted_read"
    assert BY["pandadoc_create_contact"]["cls"] == "write" and BY["pandadoc_update_contact"]["cls"] == "write"
    for name in ("pandadoc_delete_contact", "pandadoc_deactivate_workspace", "pandadoc_create_user", *SECRET_TOOLS):
        assert BY[name]["cls"] == "high_risk"
    for name, op in BY.items():
        a = G._ann(op)
        assert a.readOnlyHint is (op["cls"] in ("read", "restricted_read"))
        if op["method"] == "DELETE" or op["cls"] == "high_risk":
            assert a.destructiveHint is True
    assert G._ann(BY["pandadoc_create_contact"]).destructiveHint is False


@pytest.mark.asyncio
async def test_secret_tools_wording_and_untested_marker():
    app = _app()
    tools = {t.name: t for t in (app._tool_manager.list_tools() if _V1 else await app.list_tools())}
    for name in SECRET_TOOLS:
        assert tools[name].description.startswith("Returns a password / secret in plain text."), name
        assert BY[name]["cls"] in ("restricted_read", "high_risk")
    for name in BY:
        assert "[not yet tested with a live account]" in tools[name].description, name
        if name not in SECRET_TOOLS:
            assert "plain text" not in tools[name].description.split(".")[0]


def test_oauth_exchange_is_served_and_secret_tools_are_declared():
    assert not G.EXCLUDED and "pandadoc_create_access_token" in BY
    assert G.SECRET_TOOLS == set(SECRET_TOOLS)
    assert BY["pandadoc_create_access_token"]["body"]["kind"] == "form"


@pytest.mark.asyncio
async def test_secret_tool_returns_its_answer_and_ordinary_tools_strip_secrets():
    app = _app()
    token = {"access_token": "AT-123", "expires_in": 3600}
    with respx.mock() as mock:
        mock.route(method="POST", path="/public/v1/members/m1/token").mock(return_value=httpx.Response(200, json=token))
        out = json.loads(_text(await app.call_tool("pandadoc_create_member_token", {"member_id": "m1"})))
    assert out["access_token"] == "AT-123"
    with respx.mock() as mock:
        r = mock.route(method="POST", path="/oauth2/access_token").mock(
            return_value=httpx.Response(200, json={"access_token": "AT-9", "refresh_token": "RT-9"}))
        out = json.loads(_text(await app.call_tool("pandadoc_create_access_token", {"body": {"grant_type": "authorization_code", "client_secret": "CS-1"}})))
        req = r.calls.last.request
    assert out["access_token"] == "AT-9" and out["refresh_token"] == "RT-9"
    assert "api-key" not in {h.lower() for h in req.headers}
    leaky = {"results": [{"id": "u1", "email": "a@b.c", "password": "PW", "client_secret": "CS", "shared_key": "SK",
                          "signing_key": "SG", "access_token": "AT", "refresh_token": "RT", "api_key": "AK", "token": "TK", "key": "KY", "nested": {"webhook_key": "WK", "private_key": "PK"}}]}
    with respx.mock() as mock:
        mock.route(method="GET", path="/public/v1/users").mock(return_value=httpx.Response(200, json=leaky))
        text = _text(await app.call_tool("pandadoc_list_users", {}))
    assert "a@b.c" in text and not any(v in text for v in ("PW", "CS", "SK", "SG", "WK", "PK", "AT", "RT", "AK", "TK", "KY"))


@pytest.mark.asyncio
async def test_secret_does_not_reach_error_text():
    app = _app()
    with respx.mock() as mock:
        mock.route(method="POST", path="/public/v1/workspaces/w1/api-keys").mock(
            return_value=httpx.Response(400, json={"detail": "bad type", "api_key": "SHOULD-NOT-ECHO"}))
        text = _text(await app.call_tool("pandadoc_create_api_key", {"workspace_id": "w1", "body": {"type": "x"}}))
    assert "bad type" in text and "SHOULD-NOT-ECHO" not in text
    with respx.mock() as mock:
        mock.route(method="POST", path="/oauth2/access_token").mock(
            return_value=httpx.Response(400, json={"error": "invalid_grant", "client_secret": "CS-LEAK", "access_token": "AT-LEAK"}))
        text = _text(await app.call_tool("pandadoc_create_access_token", {"body": {"client_secret": "CS-LEAK"}}))
    assert "CS-LEAK" not in text and "AT-LEAK" not in text


@pytest.mark.asyncio
async def test_truncated_list_says_how_to_get_the_next_page():
    app = _app()
    rows = {"results": [{"id": str(i), "name": f"w{i}"} for i in range(120)]}
    with respx.mock() as mock:
        mock.route(method="GET", path="/public/v1/workspaces").mock(return_value=httpx.Response(200, json=rows))
        out = json.loads(_text(await app.call_tool("pandadoc_list_workspaces", {})))
    note = out["results"][-1]["_truncated"]
    assert "count=50" in note and "page" in note


@pytest.mark.asyncio
async def test_write_outcome_is_worded_and_sent_once():
    app = _app()
    with respx.mock() as mock:
        route = mock.route(method="DELETE", path="/public/v1/contacts/c1").mock(return_value=httpx.Response(503, text="x"))
        data = json.loads(_text(await app.call_tool("pandadoc_delete_contact", {"contact_id": "c1"})))
        assert route.call_count == 1
    assert data["error"]["retryable"] is False and "may already have been carried out" in data["error"]["message"]
    with respx.mock() as mock:
        route = mock.route(method="DELETE", path="/public/v1/contacts/c1").mock(
            return_value=httpx.Response(302, headers={"location": "http://x/y"}))
        data = json.loads(_text(await app.call_tool("pandadoc_delete_contact", {"contact_id": "c1"})))
        assert route.call_count == 1
    assert data["error"]["retryable"] is False and "may already have been carried out" in data["error"]["message"]


@pytest.mark.asyncio
async def test_write_descriptions_say_what_changes_and_recoverability():
    app = _app()
    tools = {t.name: t for t in (app._tool_manager.list_tools() if _V1 else await app.list_tools())}
    assert "cannot be restored" in tools["pandadoc_delete_contact"].description
    for name, op in BY.items():
        if op["cls"] in ("write", "high_risk"):
            assert name in G.EFFECTS, name


@pytest.mark.asyncio
async def test_secret_tool_string_not_cut_but_normal_tool_is():
    app = _app()
    tok = "T" * 2500  # fake data
    with respx.mock(assert_all_called=True) as mock:
        mock.route(method=BY["pandadoc_create_member_token"]["method"], path=_expected_path(BY["pandadoc_create_member_token"])).mock(
            return_value=httpx.Response(200, json={"link": tok}))
        out = json.loads(_text(await app.call_tool("pandadoc_create_member_token", _args(BY["pandadoc_create_member_token"]))))
    assert out["link"] == tok
    with respx.mock(assert_all_called=True) as mock:
        mock.route(method=BY["pandadoc_list_members"]["method"], path=_expected_path(BY["pandadoc_list_members"])).mock(
            return_value=httpx.Response(200, json={"note": tok}))
        out = json.loads(_text(await app.call_tool("pandadoc_list_members", _args(BY["pandadoc_list_members"]))))
    assert out["note"] == tok[:G.MAX_STR] + "…"
