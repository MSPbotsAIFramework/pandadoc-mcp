"""The six pandadoc_* tools (SOP §2/§4; docs/tickets/PRD-21287.md "Data & API contract").

Every tool returns a compact JSON string. Success returns the result body;
failure returns the structured error envelope {"error":{"code","message",
"retryable"}} from _error() — tools never raise.
"""

from collections.abc import Callable

from mcp.server.fastmcp import FastMCP

from .client import PandaDocClient, PandaDocError, dumps

DEFAULT_LIMIT = 25
MAX_LIMIT = 100
MAX_RESPONSE_CHARS = 20_000

# PandaDoc HTTP status -> our fixed error-code vocabulary (SOP §4.2).
# 409 is PandaDoc's own "wrong document state for this action" response
# (e.g. sending a document that is not in document.draft, confirmed against
# https://developers.pandadoc.com/reference/send-document) — it is a caller
# mistake, not a server problem, so it maps to invalid_argument like 400/422.
_CODE_BY_STATUS = {
    400: "invalid_argument",
    401: "unauthorized",
    403: "unauthorized",
    404: "not_found",
    409: "invalid_argument",
    422: "invalid_argument",
    429: "rate_limited",
}


def _dump(payload: dict) -> str:
    text = dumps(payload)
    if len(text) <= MAX_RESPONSE_CHARS:
        return text
    # Oversized collections should be rare given the limit/page contract below;
    # if one ever is, say so explicitly rather than ship a truncated JSON blob.
    message = (
        f"Response exceeds the {MAX_RESPONSE_CHARS}-character limit; "
        "narrow the request (e.g. a smaller limit or an additional filter)."
    )
    return dumps({"error": {"code": "upstream_error", "message": message, "retryable": False}})


def _error(exc: PandaDocError) -> str:
    code = _CODE_BY_STATUS.get(exc.status_code, "upstream_error")
    retryable = exc.status_code == 429 or exc.status_code == 0 or exc.status_code >= 500
    return _dump({"error": {"code": code, "message": str(exc), "retryable": retryable}})


def _cap_limit(limit: int) -> int:
    return max(1, min(limit, MAX_LIMIT))


def register(mcp: FastMCP, client_factory: Callable[[], PandaDocClient]) -> None:
    @mcp.tool(annotations={"readOnlyHint": True, "idempotentHint": True})
    async def pandadoc_list_templates(
        query: str | None = None,
        folder_uuid: str | None = None,
        limit: int = DEFAULT_LIMIT,
        page: int = 1,
    ) -> str:
        """List PandaDoc templates visible to the connected account.

        Args:
            query: Optional template name search term.
            folder_uuid: Optional folder id to filter by.
            limit: Max templates to return (default 25, hard cap 100).
            page: Page number, 1-based (default 1).
        """
        limit = _cap_limit(limit)
        client = client_factory()
        try:
            data = await client.get(
                "/templates", {"q": query, "folder_uuid": folder_uuid, "count": limit, "page": page}
            )
        except PandaDocError as exc:
            return _error(exc)
        results = data.get("results") or []
        templates = [
            {
                "id": t.get("id"),
                "name": t.get("name"),
                "date_created": t.get("date_created"),
                "date_modified": t.get("date_modified"),
            }
            for t in results
        ]
        # PandaDoc's list endpoints return no total count (confirmed against
        # the public docs), so has_more is inferred from page fullness — the
        # standard approximation, with the known one-page-boundary edge case
        # noted in docs/tickets/PRD-21287.md "Risks & dependencies".
        return _dump({"templates": templates, "has_more": len(results) == limit})

    @mcp.tool(annotations={"destructiveHint": False, "idempotentHint": False})
    async def pandadoc_create_document(
        template_id: str,
        recipients: list[dict],
        name: str | None = None,
        tokens: list[dict] | None = None,
        fields: list[dict] | None = None,
        metadata: dict | None = None,
        tags: list[str] | None = None,
    ) -> str:
        """Create a new document (proposal/contract) from a PandaDoc template.

        Args:
            template_id: The PandaDoc template id to build the document from.
            recipients: List of {email, first_name?, last_name?, role?}.
            name: Optional document name; PandaDoc derives one when omitted.
            tokens: Optional list of {name, value} template token substitutions.
            fields: Optional list of {field_id, value} merge-field values.
            metadata: Optional free-form metadata attached to the document.
            tags: Optional list of tag strings.
        """
        body: dict = {"template_uuid": template_id, "recipients": recipients}
        if name:
            body["name"] = name
        if tokens:
            body["tokens"] = tokens
        if fields:
            # PandaDoc's create-document endpoint takes fields as an object
            # keyed by field id (confirmed against the public docs), not the
            # list this tool accepts — the list shape is easier for an Agent
            # to construct one entry at a time.
            body["fields"] = {f["field_id"]: {"value": f["value"]} for f in fields}
        if metadata:
            body["metadata"] = metadata
        if tags:
            body["tags"] = tags

        client = client_factory()
        try:
            data = await client.post("/documents", body)
        except PandaDocError as exc:
            return _error(exc)
        # document.uploaded is surfaced as-is: PandaDoc creates documents
        # asynchronously and the caller is expected to poll
        # pandadoc_get_document_status until it reaches document.draft
        # before calling pandadoc_send_document (AC2/AC3).
        return _dump({"id": data.get("id"), "status": data.get("status"), "name": data.get("name")})

    @mcp.tool(annotations={"destructiveHint": False, "idempotentHint": False})
    async def pandadoc_send_document(
        document_id: str,
        message: str | None = None,
        subject: str | None = None,
        silent: bool = False,
    ) -> str:
        """Send a drafted document to its recipients for review or signature.

        Only documents in document.draft status can be sent; sending any
        other status returns a structured error instead of a crash (AC4).

        Args:
            document_id: The id of a document currently in draft status.
            message: Optional message included in the recipient notification email.
            subject: Optional subject line for the notification email.
            silent: If true, sends without notifying recipients (default false).
        """
        body: dict = {"silent": silent}
        if message:
            body["message"] = message
        if subject:
            body["subject"] = subject

        client = client_factory()
        try:
            data = await client.post(f"/documents/{document_id}/send", body)
        except PandaDocError as exc:
            return _error(exc)
        recipients = [
            {
                "email": r.get("email"),
                "recipient_type": r.get("recipient_type"),
                "shared_link": r.get("shared_link"),
            }
            for r in (data.get("recipients") or [])
        ]
        return _dump({"id": data.get("id"), "status": data.get("status"), "recipients": recipients})

    @mcp.tool(annotations={"readOnlyHint": True})
    async def pandadoc_list_documents(
        status: str | None = None,
        query: str | None = None,
        limit: int = DEFAULT_LIMIT,
        page: int = 1,
    ) -> str:
        """List existing documents, optionally filtered by status or a search term.

        Args:
            status: Optional PandaDoc document.* status value to filter by.
            query: Optional free-text search over document name/reference number.
            limit: Max documents to return (default 25, hard cap 100).
            page: Page number, 1-based (default 1).
        """
        limit = _cap_limit(limit)
        client = client_factory()
        try:
            data = await client.get(
                "/documents", {"status": status, "q": query, "count": limit, "page": page}
            )
        except PandaDocError as exc:
            return _error(exc)
        results = data.get("results") or []
        documents = [
            {
                "id": d.get("id"),
                "name": d.get("name"),
                "status": d.get("status"),
                "date_created": d.get("date_created"),
                "date_sent": d.get("date_sent"),
                "date_completed": d.get("date_completed"),
            }
            for d in results
        ]
        return _dump({"documents": documents, "has_more": len(results) == limit})

    @mcp.tool(annotations={"readOnlyHint": True, "idempotentHint": True})
    async def pandadoc_get_document_status(document_id: str) -> str:
        """Get a document's current status — the cheap polling check.

        Returns only id/name/status and a few date fields, without recipients
        or pricing (use pandadoc_get_document_details for that).

        Args:
            document_id: The document id to check.
        """
        client = client_factory()
        try:
            data = await client.get(f"/documents/{document_id}")
        except PandaDocError as exc:
            return _error(exc)
        return _dump(
            {
                "id": data.get("id"),
                "name": data.get("name"),
                "status": data.get("status"),
                "date_sent": data.get("date_sent"),
                "date_completed": data.get("date_completed"),
                "expiration_date": data.get("expiration_date"),
            }
        )

    @mcp.tool(annotations={"readOnlyHint": True, "idempotentHint": True})
    async def pandadoc_get_document_details(document_id: str) -> str:
        """Get per-recipient progress and the pricing total for one document.

        Use this to answer "where is this proposal/contract right now" in
        detail; use pandadoc_get_document_status for a cheap status-only poll.

        Args:
            document_id: The document id to inspect.
        """
        client = client_factory()
        try:
            data = await client.get(f"/documents/{document_id}/details")
        except PandaDocError as exc:
            return _error(exc)
        recipients = [
            {
                "email": r.get("email"),
                "recipient_type": r.get("recipient_type"),
                "has_completed": r.get("has_completed"),
                "signature_date": r.get("signature_date"),
            }
            for r in (data.get("recipients") or [])
        ]
        return _dump(
            {
                "id": data.get("id"),
                "name": data.get("name"),
                "status": data.get("status"),
                "recipients": recipients,
                # grand_total is a top-level field in PandaDoc's response (not
                # nested under "pricing"), confirmed against the public docs;
                # it is null when the document has no pricing table.
                "grand_total": data.get("grand_total"),
            }
        )
