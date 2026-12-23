"""Per-tool wording and flags for the signing-services tools (hooks read by generated.py)."""
UNTESTED = True
PAGING_PARAMS = (("limit", "offset"),)
SECRET_TOOLS = frozenset({"pandadoc_details_notarization_request"})
# Link / URL fields are withheld from every other tool (the secret tool above is exempt).
DROP_PATTERN = r"(^|_)(links?|urls?|download_links?|download_urls?)$"

EFFECTS = {
    "pandadoc_list_notaries": "Returns notary names, emails and commission details of the organization. Use limit and offset to page.",
    "pandadoc_list_notarization_requests": "Returns requests with their signers and document references. Use limit and offset to page.",
    "pandadoc_details_notarization_request": "Returns time-limited download links for signed documents and the session recording; treat them as secrets.",
    "pandadoc_create_notarization_request": (
        "Changes data: creates a notarization request for a draft document, invites the signers by email (unless "
        "disable_invitees_notifications is true) and connects a notary. Not idempotent: sending it twice creates two requests. "
        "To undo, delete the request (only possible in status SENT, WAITING_FOR_NOTARY or INCOMPLETE)."),
    "pandadoc_delete_notarization_request": (
        "Changes data: deletes the notarization request. Permanent, it cannot be restored. Only requests in status SENT, "
        "WAITING_FOR_NOTARY or INCOMPLETE can be deleted; others fail with 400."),
}
