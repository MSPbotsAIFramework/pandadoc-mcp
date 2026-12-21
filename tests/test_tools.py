"""tests/test_tools.py — tools/list snapshot + the automated cases from
docs/tickets/PRD-21287.ac.json (TC1-TC12, TC14). Mocked PandaDoc responses;
no real vendor account needed (TC1b/TC14b need one and are tracked separately
in the .ac.json as manual, not-blocking cases)."""

import json

import pytest
from mcp.server.fastmcp import FastMCP

from pandadoc_mcp import tools
from pandadoc_mcp.client import PandaDocError


class FakeClient:
    """Stands in for PandaDocClient: returns a canned response, or raises a
    canned PandaDocError, and records every call made against it."""

    def __init__(self, response=None, error=None):
        self.response = response
        self.error = error
        self.calls = []

    async def get(self, path, params=None):
        self.calls.append(("GET", path, params))
        if self.error:
            raise self.error
        return self.response

    async def post(self, path, json_body=None):
        self.calls.append(("POST", path, json_body))
        if self.error:
            raise self.error
        return self.response


@pytest.fixture
def harness():
    """(mcp, set_client) — set_client swaps the FakeClient the tools see."""
    holder: dict = {}
    mcp = FastMCP(name="pandadoc-mcp-test", stateless_http=True)
    tools.register(mcp, lambda: holder["client"])

    def set_client(client: FakeClient) -> None:
        holder["client"] = client

    return mcp, set_client


async def _call(mcp, name: str, arguments: dict) -> dict:
    content, _ = await mcp.call_tool(name, arguments)
    return json.loads(content[0].text)


# ─── tools/list snapshot ──────────────────────────────────────────────────────


async def test_tools_list_snapshot(harness):
    mcp, _ = harness
    listed = await mcp.list_tools()
    names = sorted(t.name for t in listed)
    assert names == [
        "pandadoc_create_document",
        "pandadoc_get_document_details",
        "pandadoc_get_document_status",
        "pandadoc_get_template_details",
        "pandadoc_list_documents",
        "pandadoc_list_templates",
        "pandadoc_send_document",
    ]
    by_name = {t.name: t for t in listed}
    assert by_name["pandadoc_create_document"].inputSchema["required"] == [
        "template_id",
        "recipients",
    ]
    assert by_name["pandadoc_send_document"].inputSchema["required"] == ["document_id"]
    assert by_name["pandadoc_get_document_status"].inputSchema["required"] == ["document_id"]
    assert by_name["pandadoc_get_document_details"].inputSchema["required"] == ["document_id"]


# ─── TC1 / TC1b / TC2 — pandadoc_list_templates ──────────────────────────────


async def test_list_templates_returns_account_templates(harness):
    mcp, set_client = harness
    set_client(
        FakeClient(
            response={
                "results": [
                    {
                        "id": "tpl-1",
                        "name": "NDA",
                        "date_created": "2026-01-01T00:00:00Z",
                        "date_modified": "2026-01-02T00:00:00Z",
                    }
                ]
            }
        )
    )
    result = await _call(mcp, "pandadoc_list_templates", {})
    assert result == {
        "templates": [
            {
                "id": "tpl-1",
                "name": "NDA",
                "date_created": "2026-01-01T00:00:00Z",
                "date_modified": "2026-01-02T00:00:00Z",
            }
        ],
        "has_more": False,
    }


async def test_list_templates_no_match_returns_empty_list(harness):
    mcp, set_client = harness
    set_client(FakeClient(response={"results": []}))
    result = await _call(mcp, "pandadoc_list_templates", {"query": "does-not-exist"})
    assert result == {"templates": [], "has_more": False}


# ─── TC3 / TC4 — pandadoc_create_document ────────────────────────────────────


async def test_create_document_returns_id_and_initial_status(harness):
    mcp, set_client = harness
    set_client(
        FakeClient(response={"id": "doc-1", "name": "Proposal", "status": "document.uploaded"})
    )
    result = await _call(
        mcp,
        "pandadoc_create_document",
        {"template_id": "tpl-1", "recipients": [{"email": "a@example.com"}]},
    )
    assert result == {"id": "doc-1", "status": "document.uploaded", "name": "Proposal"}


async def test_create_document_reshapes_fields_list_into_pandadoc_object(harness):
    mcp, set_client = harness
    client = FakeClient(response={"id": "doc-2", "name": "Proposal 2", "status": "document.draft"})
    set_client(client)
    await _call(
        mcp,
        "pandadoc_create_document",
        {
            "template_id": "tpl-1",
            "recipients": [{"email": "a@example.com"}],
            "fields": [{"field_id": "client.name", "value": "Acme"}],
        },
    )
    # fields, when supplied, are reshaped into the {field_id: {value}} object
    # PandaDoc's create-document endpoint expects (confirmed against the
    # public docs) -- the tool itself accepts a list, which is easier for an
    # Agent to build one entry at a time.
    _, _, body = client.calls[0]
    assert body["fields"] == {"client.name": {"value": "Acme"}}


async def test_create_document_unknown_template_returns_not_found(harness):
    mcp, set_client = harness
    set_client(FakeClient(error=PandaDocError(404, "Template not found")))
    result = await _call(
        mcp,
        "pandadoc_create_document",
        {"template_id": "missing", "recipients": [{"email": "a@example.com"}]},
    )
    assert result["error"]["code"] == "not_found"
    assert result["error"]["retryable"] is False


# ─── TC5 / TC6 — pandadoc_send_document ──────────────────────────────────────


async def test_send_document_from_draft_returns_sent_with_recipients(harness):
    mcp, set_client = harness
    set_client(
        FakeClient(
            response={
                "id": "doc-1",
                "status": "document.sent",
                "recipients": [
                    {
                        "email": "a@example.com",
                        "recipient_type": "signer",
                        "shared_link": "https://app.pandadoc.com/document/abc",
                    }
                ],
            }
        )
    )
    result = await _call(mcp, "pandadoc_send_document", {"document_id": "doc-1"})
    assert result["status"] == "document.sent"
    assert result["recipients"] == [
        {
            "email": "a@example.com",
            "recipient_type": "signer",
            "shared_link": "https://app.pandadoc.com/document/abc",
        }
    ]


async def test_send_document_non_draft_returns_invalid_argument(harness):
    mcp, set_client = harness
    # PandaDoc returns 409 for "wrong status to send" (confirmed against the
    # public docs: "You can only send a document in the document.draft status").
    set_client(FakeClient(error=PandaDocError(409, "Document is not in draft status")))
    result = await _call(mcp, "pandadoc_send_document", {"document_id": "doc-1"})
    assert result["error"]["code"] == "invalid_argument"
    assert result["error"]["retryable"] is False


# ─── TC7 — pandadoc_get_document_status ──────────────────────────────────────


async def test_get_document_status_excludes_details_payload(harness):
    mcp, set_client = harness
    set_client(
        FakeClient(
            response={
                "id": "doc-1",
                "name": "Proposal",
                "status": "document.sent",
                "date_sent": "2026-01-03T00:00:00Z",
                "date_completed": None,
                "expiration_date": None,
                # a real response also carries recipients/pricing at other
                # endpoints; the status tool must not surface them even if
                # (hypothetically) present on this payload.
                "recipients": [{"email": "a@example.com"}],
            }
        )
    )
    result = await _call(mcp, "pandadoc_get_document_status", {"document_id": "doc-1"})
    assert set(result.keys()) == {
        "id",
        "name",
        "status",
        "date_sent",
        "date_completed",
        "expiration_date",
    }


# ─── TC8 / TC9 / TC10 — pandadoc_get_document_details ────────────────────────


async def test_get_document_details_shows_completed_recipient(harness):
    mcp, set_client = harness
    set_client(
        FakeClient(
            response={
                "id": "doc-1",
                "name": "Proposal",
                "status": "document.completed",
                "recipients": [
                    {
                        "email": "a@example.com",
                        "recipient_type": "signer",
                        "has_completed": True,
                        "signature_date": "2026-01-05T00:00:00Z",
                    }
                ],
                "grand_total": None,
            }
        )
    )
    result = await _call(mcp, "pandadoc_get_document_details", {"document_id": "doc-1"})
    assert result["recipients"][0]["has_completed"] is True
    assert result["recipients"][0]["signature_date"] == "2026-01-05T00:00:00Z"


async def test_get_document_details_returns_grand_total(harness):
    mcp, set_client = harness
    set_client(
        FakeClient(
            response={
                "id": "doc-1",
                "name": "Proposal",
                "status": "document.sent",
                "recipients": [],
                # grand_total is a top-level field in PandaDoc's response, not
                # nested under "pricing" (confirmed against the public docs).
                "grand_total": {"amount": "99.00", "currency": "USD"},
            }
        )
    )
    result = await _call(mcp, "pandadoc_get_document_details", {"document_id": "doc-1"})
    assert result["grand_total"] == {"amount": "99.00", "currency": "USD"}


async def test_get_document_details_unknown_id_returns_not_found(harness):
    mcp, set_client = harness
    set_client(FakeClient(error=PandaDocError(404, "Document not found")))
    result = await _call(mcp, "pandadoc_get_document_details", {"document_id": "missing"})
    assert result["error"]["code"] == "not_found"


# ─── TC11 / TC12 — pandadoc_list_documents ────────────────────────────────────


async def test_list_documents_filters_by_status(harness):
    mcp, set_client = harness
    client = FakeClient(
        response={
            "results": [
                {"id": "doc-1", "name": "A", "status": "document.completed",
                 "date_created": "2026-01-01T00:00:00Z", "date_sent": "2026-01-02T00:00:00Z",
                 "date_completed": "2026-01-03T00:00:00Z"}
            ]
        }
    )
    set_client(client)
    result = await _call(mcp, "pandadoc_list_documents", {"status": "document.completed"})
    assert result["documents"][0]["status"] == "document.completed"
    _, _, params = client.calls[0]
    assert params["status"] == "document.completed"


async def test_list_documents_limit_is_capped_at_100(harness):
    mcp, set_client = harness
    client = FakeClient(response={"results": []})
    set_client(client)
    await _call(mcp, "pandadoc_list_documents", {"limit": 500})
    _, _, params = client.calls[0]
    assert params["count"] == 100


# ─── TC14 — invalid API key surfaces as a structured error, not a crash ──────


async def test_invalid_api_key_returns_structured_unauthorized_error(harness):
    mcp, set_client = harness
    set_client(FakeClient(error=PandaDocError(401, "Invalid API key")))
    result = await _call(mcp, "pandadoc_list_templates", {})
    assert result == {
        "error": {
            "code": "unauthorized",
            "message": "PandaDoc API error 401: Invalid API key",
            "retryable": False,
        }
    }

async def test_reference_metadata():
    tool = "pandadoc_get_template_details"
    for returned in ["abc","other"]:
        client = FakeClient(response={"id":returned,"name":"Fixture","tokens":["hidden"]})
        app = FastMCP("test")
        tools.register(app, lambda: client)
        assert (await _call(app, tool, {"template_id":".."}))["error"]["code"] == "invalid_argument"
        result = await _call(app, tool, {"template_id":"abc"})
        assert "error" in result if returned=="other" else result=={"id":"abc","name":"Fixture"}
        assert client.calls == [("GET","/templates/abc/details",None)]
