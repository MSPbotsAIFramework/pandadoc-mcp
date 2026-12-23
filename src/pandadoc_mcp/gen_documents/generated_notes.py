"""Per-tool wording and flags for the Documents tools (hooks read by generated.py)."""
from .generated_ops import OPS

UNTESTED = True
PAGING_PARAMS = (("count", "page"), ("limit", "offset"))

# Links, tokens and session keys that give access to a document without an API key; ordinary tools never return them.
# The three tools in SECRET_TOOLS return their own secret (an id or token that is not named like one of these keys).
DROP_FIELDS = ("shared_link", "share_link", "sharelink", "signing_link", "session_id", "e_token", "etoken",
               "api_key", "apikey", "password", "secret", "client_secret", "access_token", "refresh_token",
               "token", "download_url", "download_link")
DROP_PATTERN = r"shared?_?link|signing_?(link|key)|share_?(url|token)|session_?(id|key)|api_?key|password|secret|access_?token|^(e_?)?token$|download_?(url|link)|(sign|signing|share|shared|embed|embedded|view|access|public|magic|editing|shareable|redirect)_?(url|link)s?|(editor|auth)_?token|bearer"

SECRET_TOOLS = frozenset((
    "pandadoc_create_document_signing_session",  # the session id opens the signing page without a login
    "pandadoc_create_document_editing_session",  # the E-Token opens the embedded editor
    "pandadoc_details_docx_export_task",  # a finished task carries a download link
))

# Binary answers (PDF / zip) cannot be carried in a text answer: the client would return garbage, so they are not served.
EXCLUDED = {
    "pandadoc_download_document": "Returns a binary PDF/zip, which cannot be carried in a text tool answer.",
    "pandadoc_download_protected_document": "Returns a binary PDF/zip, which cannot be carried in a text tool answer.",
}

ACK_ID = ("pandadoc_create_document_full",)
ACK_KEY = "id"
OVERWRITES = ("pandadoc_revert_document_to_draft",)
ADDITIVE = ("pandadoc_move_document_to_folder",)

EFFECTS = {
    "pandadoc_get_document_summary": "Reads AI output for a document or search and may start an AI processing job; 202 means pending, ask again later. Changes no document: nothing to undo.",
    "pandadoc_get_document_content": "Reads AI output for a document or search and may start an AI processing job; 202 means pending, ask again later. Changes no document: nothing to undo.",
    "pandadoc_get_document_ai_metadata": "Reads AI output for a document or search and may start an AI processing job; 202 means pending, ask again later. Changes no document: nothing to undo.",
    "pandadoc_batch_get_document_ai_metadata": "Reads AI output for a document or search and may start an AI processing job; 202 means pending, ask again later. Changes no document: nothing to undo.",
    "pandadoc_search_documents_ai": "Reads AI output for a document or search and may start an AI processing job; 202 means pending, ask again later. Changes no document: nothing to undo.",
    "pandadoc_create_document_full": "Creates a new document (from a template, file or URL) in PandaDoc; it is not sent to anyone. "
        "Undo: delete the new document with pandadoc_delete_document.",
    "pandadoc_update_document": "Changes a draft document's name, recipients, fields, tokens or metadata; the sent values replace the old ones. "
        "Not undoable through the API.",
    "pandadoc_revert_document_to_draft": "Moves the document back to Draft; signing progress and sent state are lost. Can be sent again afterwards.",
    "pandadoc_move_document_to_folder": "Moves the document to another folder. Undo: move it back.",
    "pandadoc_append_content_library_item_to_document": "Adds a Content Library item to the end of the document, changing its content. Not undoable through the API.",
    "pandadoc_create_document_folder": "Creates a document folder. Undo: none through this API (no folder delete tool).",
    "pandadoc_update_document_folder": "Renames a document folder. Undo: rename it back.",
    "pandadoc_create_export_docx_task": "Starts an asynchronous DOCX export job (creates a task, changes no document). Undo: nothing to restore. Poll with pandadoc_details_docx_export_task.",
    "pandadoc_bulk_delete_documents": "Deletes the listed documents. PandaDoc documents no way to restore them through the API: treat as permanent.",
    "pandadoc_delete_document": "Deletes the document. By default (forever=true) it is permanent and cannot be recovered; "
        "with forever=false it goes to the Trash Bin where it can be restored in PandaDoc.",
    "pandadoc_update_document_status": "Manually sets the document status (e.g. completed, voided, declined) and may notify recipients. "
        "Not undoable except by reverting a document to draft where allowed.",
    "pandadoc_send_document_full": "Sends the document by email/link to its recipients and locks it for editing. Cannot be unsent; recipients are notified unless silent.",
    "pandadoc_create_document_editing_session": "Creates an Embedded Editor session for a user and returns a token that grants editing access. "
        "Undo: nothing to restore; it expires after the lifetime, and creating a new session replaces the previous one.",
    "pandadoc_create_document_signing_session": "Creates a signing session for a recipient and returns an id that opens the signing page without a login. "
        "Undo: nothing to restore; it expires after the lifetime.",
    "pandadoc_transfer_document_ownership": "Changes the owner of one document to another workspace member. Undo: transfer it back.",
    "pandadoc_transfer_all_documents_ownership": "Changes the owner of ALL documents of one member to another member. Undo: only by transferring again, with no way to list which were moved.",
}
SENSITIVE = {
    "pandadoc_search_documents": "Returns document names, statuses, owners and metadata.",
    "pandadoc_details_document": "Returns recipients (names, emails), field values, pricing and metadata; access links are withheld.",
}
for _op in OPS:
    if _op["name"] in SENSITIVE and SENSITIVE[_op["name"]] not in _op["summary"]:
        _op["summary"] += " " + SENSITIVE[_op["name"]]
