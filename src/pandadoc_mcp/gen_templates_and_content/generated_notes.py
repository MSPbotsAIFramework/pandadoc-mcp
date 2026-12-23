"""Vendor wording and flags for the generated tools of this module (read by generated.py)."""

UNTESTED = True
PAGING_PARAMS = (("count", "page"),)
# No generated tool of this module returns these; they are dropped anywhere they show up in an answer.
DROP_FIELDS = ("e_token", "e-token", "etoken", "editing_token", "embedded_editor_token")

SECRET_TOOLS = frozenset({"pandadoc_create_template_editing_session"})

EFFECTS = {
    "pandadoc_create_content_library_item": "Creates a new content library item; nothing existing is changed. No delete tool is provided for it.",
    "pandadoc_create_template": "Creates a new template; existing templates are not changed. The template is deletable with pandadoc_delete_template.",
    "pandadoc_duplicate_template": "Creates a copy of the template in the same workspace; the original is not changed.",
    "pandadoc_delete_template": "Deletes the template. This tool set has no restore operation, so treat the deletion as permanent.",
    "pandadoc_update_template": "Changes the template variables (tokens) and roles that are sent; only works while the template is in status template.PROCESSED. Not undoable except by sending the old values again.",
    "pandadoc_create_template_editing_session": "Creates an Embedded Editor session and invalidates any earlier session of the same user and template.",
    "pandadoc_update_template_settings": "Changes the template language; the previous value is not kept.",
    "pandadoc_update_template_sharing_settings": "Replaces the whole list of workspaces the template is shared with: any workspace left out is unshared.",
    "pandadoc_create_template_folder": "Creates a new template folder; nothing existing is changed.",
    "pandadoc_update_template_folder": "Renames the template folder; the old name is not kept.",
    "pandadoc_update_template_approval_workflow": "Creates or replaces the whole approval workflow of the template (full end-state, not a merge); the previous configuration is lost.",
}

OVERWRITES = ("pandadoc_update_template_sharing_settings", "pandadoc_update_template_approval_workflow")
NOT_IDEMPOTENT = ("pandadoc_create_template_editing_session",)

