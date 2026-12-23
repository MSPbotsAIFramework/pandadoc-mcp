"""PandaDoc document-components settings for the shared registrar (generated.py)."""

# Every generated tool is marked untested: no live account has been used.
UNTESTED = True

# No tool of this module returns a password, key or token in plain text, so nothing is withheld from registration.
NEVER_SERVED = frozenset()

# Links that let anyone open or sign a document, and credentials, are dropped from every response of every tool.
DROP_FIELDS = ("shared_link", "share_link", "sharing_link", "signing_link", "access_link", "download_link", "download_url",
               "access_token", "refresh_token", "api_key", "secret", "password")
DROP_PATTERN = r"password|secret|token|api_?key|shared_?link|share_?link|signing_?(link|key)|access_?link|download_?(link|url)|(sign|signing|share|shared|embed|embedded|view|access|public|magic|editing|shareable|redirect)_?(url|link)s?|(editor|auth)_?token|bearer"

# Paging: the audit trail uses limit/offset (see PAGING_PARAMS in generated.py); the other lists have no paging parameter.

# Binary file download: the shared client reads responses as JSON or text, so a file would come back cut and unreadable.
EXCLUDED = {
    "pandadoc_download_document_attachment": "returns the raw attachment file; the client cannot carry binary content",
}

EFFECTS = {
    "pandadoc_update_document_auto_reminder_settings":
        "Changes the document's auto reminder settings (enabled, delivery method, delays); the given values replace the current ones. "
        "Reminders are then sent to recipients by email or SMS. Can be changed back by calling it again.",
    "pandadoc_create_document_linked_object":
        "Adds a link between the document and an entity of an integration. Remove it with pandadoc_delete_document_linked_object.",
    "pandadoc_delete_document_linked_object":
        "Removes the link between the document and the integration entity. The document and the entity are kept; "
        "the link can be created again.",
    "pandadoc_refresh_document_linked_object":
        "Asks PandaDoc to refresh the data of a linked object in the document; changes the document's merged values.",
    "pandadoc_create_document_attachment":
        "Adds an attachment to the document. Not idempotent: sending it twice adds two attachments. "
        "Remove one with pandadoc_delete_document_attachment.",
    "pandadoc_delete_document_attachment":
        "Deletes the attachment from the document. Not recoverable through the API; upload the file again to restore it.",
    "pandadoc_update_document_fields_assignment":
        "Changes which recipient each listed field is assigned to. Can be changed back by assigning again.",
    "pandadoc_create_document_fields":
        "Adds fields to the document. Not idempotent: sending it twice adds the fields twice.",
    "pandadoc_update_document_settings":
        "Changes the document settings (expiry, language, signature type, suggest edits); the given values replace the current ones.",
    "pandadoc_create_document_recipient":
        "Adds a recipient to the document; PandaDoc may email the person. Remove with pandadoc_delete_document_recipient.",
    "pandadoc_delete_document_recipient":
        "Removes the recipient from the document, including their fields and signing state. Not recoverable; add the recipient again to restore access.",
    "pandadoc_update_document_recipient":
        "Changes the recipient's details (name, email, signing order, fields); the given values replace the current ones.",
    "pandadoc_reassign_document_recipient":
        "Hands the recipient's role to another person; PandaDoc may email the new person. The previous recipient loses access.",
    "pandadoc_create_manual_reminder":
        "Sends a reminder email or SMS to the listed recipients right away. It cannot be recalled and sending it twice sends two messages.",
    "pandadoc_create_document_section":
        "Starts an upload that adds a section to the document; check it with pandadoc_status_document_section_upload. "
        "Not idempotent: sending it twice adds two sections.",
    "pandadoc_delete_document_section":
        "Deletes the section and its content from the document. Not recoverable through the API.",
    "pandadoc_create_dsv_named_items":
        "Adds named items (sections or headings) to the document structure view. Not idempotent: sending it twice adds them twice.",
}

# Tools that add something and never overwrite existing values.
ADDITIVE = frozenset(("pandadoc_create_document_linked_object", "pandadoc_create_document_attachment",
                      "pandadoc_create_document_fields", "pandadoc_create_document_section",
                      "pandadoc_create_dsv_named_items", "pandadoc_refresh_document_linked_object"))
OVERWRITES = frozenset(("pandadoc_update_document_auto_reminder_settings", "pandadoc_update_document_settings",
                        "pandadoc_update_document_recipient", "pandadoc_update_document_fields_assignment"))
NOT_IDEMPOTENT = frozenset(("pandadoc_create_manual_reminder", "pandadoc_create_document_recipient",
                            "pandadoc_reassign_document_recipient"))
