"""A change is sent to PandaDoc once, redirects are not followed, and an unclear outcome is reported as such."""

import json

import httpx
import pytest

from pandadoc_mcp import client as client_mod
from pandadoc_mcp import middleware, tools
from pandadoc_mcp.client import GeneratedClient, PandaDocClient, PandaDocError
from pandadoc_mcp.config import Settings

REAL_ASYNC_CLIENT = httpx.AsyncClient
OUTCOMES = [
    httpx.Response(500, text="boom"),
    httpx.Response(503, text="boom", headers={"Retry-After": "0"}),
    httpx.Response(302, headers={"Location": "https://elsewhere.example/x"}),
    httpx.Response(204),
    httpx.Response(200, content=b""),
    httpx.Response(200, text="<html>login</html>", headers={"content-type": "text/html"}),
    httpx.ReadTimeout("t"),
    httpx.ConnectError("c"),
    httpx.RemoteProtocolError("d"),
]


@pytest.fixture
def upstream(monkeypatch):
    seen = []
    holder = {}

    def handler(request):
        seen.append(request)
        out = holder["outcome"]
        if isinstance(out, Exception):
            raise out
        return out

    def factory(*a, **kw):
        assert kw.get("follow_redirects") is False or holder.get("get")
        return REAL_ASYNC_CLIENT(*a, transport=httpx.MockTransport(handler), **kw)

    async def no_sleep(_):
        return None

    monkeypatch.setattr(client_mod.httpx, "AsyncClient", factory)
    monkeypatch.setattr(client_mod.asyncio, "sleep", no_sleep)
    token = middleware._api_key_var.set("k")
    yield seen, holder
    middleware._api_key_var.reset(token)


def _client():
    return PandaDocClient(Settings())


@pytest.mark.parametrize("outcome", OUTCOMES, ids=lambda o: repr(o)[:40])
async def test_tool_write_unknown_outcome(upstream, outcome):
    seen, holder = upstream
    holder["outcome"] = outcome
    for call in (
        tools_call("pandadoc_create_document", {"template_id": "t", "recipients": []}),
        tools_call("pandadoc_send_document", {"document_id": "d"}),
    ):
        seen.clear()
        err = json.loads(await call)["error"]
        assert len(seen) == 1
        assert err["retryable"] is False
        assert "may already have been carried out" in err["message"] and "do not run it again" in err["message"]


def tools_call(name, args):
    from mcp.server.fastmcp import FastMCP

    mcp = FastMCP("t")
    tools.register(mcp, _client)

    async def run():
        out = await mcp.call_tool(name, args)
        content = out[0] if isinstance(out, tuple) else out
        return content[0].text

    return run()


async def test_tool_write_429_not_carried_out(upstream):
    seen, holder = upstream
    holder["outcome"] = httpx.Response(429, headers={"Retry-After": "0"}, text="slow down")
    err = json.loads(await tools_call("pandadoc_send_document", {"document_id": "d"}))["error"]
    assert len(seen) == 1
    assert err["retryable"] is True and err["code"] == "rate_limited"
    assert "Not carried out" in err["message"]


async def test_tool_write_400_shows_vendor_reason(upstream):
    seen, holder = upstream
    holder["outcome"] = httpx.Response(400, json={"info_message": "recipients are invalid"})
    err = json.loads(await tools_call("pandadoc_create_document", {"template_id": "t", "recipients": []}))["error"]
    assert len(seen) == 1
    assert err["code"] == "invalid_argument" and err["retryable"] is False
    assert "recipients are invalid" in err["message"]


async def test_tool_write_success(upstream):
    seen, holder = upstream
    holder["outcome"] = httpx.Response(201, json={"id": "d1", "status": "document.uploaded", "name": "n"})
    out = json.loads(await tools_call("pandadoc_create_document", {"template_id": "t", "recipients": []}))
    assert out == {"id": "d1", "status": "document.uploaded", "name": "n"}
    assert len(seen) == 1


@pytest.mark.parametrize("method", ["POST", "PUT", "PATCH", "DELETE"])
@pytest.mark.parametrize("outcome", [o for o in OUTCOMES if isinstance(o, Exception) or o.status_code in (302, 429, 500, 503)], ids=lambda o: repr(o)[:40])
async def test_generated_client_write_sent_once(upstream, outcome, method):
    seen, holder = upstream
    holder["outcome"] = outcome
    with pytest.raises(Exception) as caught:
        await GeneratedClient(Settings()).request(method, "/public/v1/documents", json_body={"a": 1})
    assert len(seen) == 1
    st = getattr(caught.value, "status_code", None)
    assert st in (0, 302, 500, 503)  # the generated tool words these as an unknown outcome


async def test_generated_client_write_429_single_send(upstream):
    seen, holder = upstream
    holder["outcome"] = httpx.Response(429, headers={"Retry-After": "0"})
    with pytest.raises(PandaDocError) as caught:
        await GeneratedClient(Settings()).request("POST", "/public/v1/documents", json_body={})
    assert caught.value.status_code == 429 and len(seen) == 1


async def test_generated_client_write_non_json_is_error(upstream):
    seen, holder = upstream
    holder["outcome"] = httpx.Response(200, text="<html>", headers={"content-type": "text/html"})
    with pytest.raises(PandaDocError):
        await GeneratedClient(Settings()).request("POST", "/public/v1/documents", json_body={})
    assert len(seen) == 1


async def test_get_still_retries(upstream):
    seen, holder = upstream
    holder["outcome"] = httpx.Response(500, text="boom")
    holder["get"] = True
    with pytest.raises(PandaDocError):
        await _client().get("/documents")
    assert len(seen) == client_mod.MAX_ATTEMPTS


async def test_side_effect_get_sent_once(upstream):
    seen, holder = upstream
    holder["outcome"] = httpx.Response(503, text="secret-body")
    with pytest.raises(PandaDocError) as caught:
        await GeneratedClient(Settings()).request("GET", "/public/v1/x", side_effect=True)
    assert len(seen) == 1 and caught.value.unknown and "secret-body" not in str(caught.value)


@pytest.mark.parametrize("resp", [httpx.Response(200, content=b""), httpx.Response(200, text="hi")])
async def test_side_effect_get_empty_or_text_unknown(upstream, resp):
    seen, holder = upstream
    holder["outcome"] = resp
    with pytest.raises(PandaDocError) as caught:
        await GeneratedClient(Settings()).request("GET", "/public/v1/x", side_effect=True)
    assert caught.value.unknown


async def test_side_effect_get_json_ok(upstream):
    seen, holder = upstream
    holder["outcome"] = httpx.Response(200, json={"ok": 1})
    assert await GeneratedClient(Settings()).request("GET", "/public/v1/x", side_effect=True) == {"ok": 1}


async def test_form_body_token_path_has_no_api_key(upstream):
    seen, holder = upstream
    holder["outcome"] = httpx.Response(200, json={"access_token": "a"})
    token = middleware._api_key_var.set(None)
    try:
        out = await GeneratedClient(Settings()).request(
            "POST", "/oauth2/access_token", form_body={"client_id": "c", "client_secret": "s", "x": None}
        )
    finally:
        middleware._api_key_var.reset(token)
    assert out == {"access_token": "a"}
    req = seen[0]
    assert "authorization" not in req.headers
    assert req.headers["content-type"] == "application/x-www-form-urlencoded"
    assert req.content == b"client_id=c&client_secret=s"


async def test_form_body_other_path_keeps_api_key(upstream):
    seen, holder = upstream
    holder["outcome"] = httpx.Response(200, json={})
    await GeneratedClient(Settings()).request("POST", "/public/v1/x", form_body={"a": "b"})
    assert seen[0].headers["authorization"] == "API-Key k"


async def test_4xx_message_redacted_5xx_status_only(upstream):
    seen, holder = upstream
    holder["outcome"] = httpx.Response(400, json={"info_message": "bad token=abc123 see https://x.example/l?t=1"})
    with pytest.raises(PandaDocError) as caught:
        await GeneratedClient(Settings()).request("POST", "/public/v1/x", json_body={})
    assert "abc123" not in str(caught.value) and "x.example" not in str(caught.value) and "bad" in str(caught.value)
    holder["outcome"] = httpx.Response(400, json={"access_token": "zzz", "msg": "m"})
    with pytest.raises(PandaDocError) as caught:
        await GeneratedClient(Settings()).request("POST", "/public/v1/x", json_body={})
    assert "zzz" not in str(caught.value)
    holder["outcome"] = httpx.Response(302, text="secret", headers={"Location": "https://e.example/"})
    with pytest.raises(PandaDocError) as caught:
        await GeneratedClient(Settings()).request("POST", "/public/v1/x", json_body={})
    assert "secret" not in str(caught.value) and "e.example" not in str(caught.value)


async def test_get_binary_and_text_capped(upstream):
    seen, holder = upstream
    holder["get"] = True
    holder["outcome"] = httpx.Response(200, content=b"%PDF" * 10, headers={"content-type": "application/pdf"})
    out = await GeneratedClient(Settings()).request("GET", "/public/v1/x")
    assert out == {"binary": True, "content_type": "application/pdf", "size": 40,
                   "note": "binary file; not returned by this tool"}
    holder["outcome"] = httpx.Response(200, text="a" * 5000, headers={"content-type": "text/plain"})
    out = await GeneratedClient(Settings()).request("GET", "/public/v1/x")
    assert len(out["text"]) == 2000


async def test_write_204_returns_none(upstream):
    seen, holder = upstream
    holder["outcome"] = httpx.Response(204)
    assert await GeneratedClient(Settings()).request("DELETE", "/public/v1/x") is None


@pytest.mark.parametrize("method", ["POST", "PUT", "PATCH", "DELETE"])
async def test_generated_client_write_empty_200_unknown_204_ok(upstream, method):
    seen, holder = upstream
    holder["outcome"] = httpx.Response(200, content=b"")
    with pytest.raises(PandaDocError) as caught:
        await GeneratedClient(Settings()).request(method, "/public/v1/documents", json_body={"a": 1})
    assert caught.value.unknown and len(seen) == 1
    holder["outcome"] = httpx.Response(204)
    assert await GeneratedClient(Settings()).request(method, "/public/v1/documents", json_body={"a": 1}) is None
