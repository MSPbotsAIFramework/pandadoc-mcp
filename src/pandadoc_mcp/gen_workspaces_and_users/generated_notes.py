"""Vendor wording and flags for the workspaces and users tools (read by generated.py)."""
import re

UNTESTED = True

# PandaDoc pages with count and page.
PAGING_PARAMS = (("count", "page"),)

# Only these tools return a secret in plain text; generated.py skips the withholding rules for them alone and words
# their description. Every other tool strips the fields below.
SECRET_TOOLS = frozenset(("pandadoc_create_member_token", "pandadoc_create_api_key", "pandadoc_create_access_token"))
DROP_FIELDS = ("password", "client_secret", "shared_key", "signing_key", "private_key", "webhook_key", "secret",
               "access_token", "refresh_token", "api_key", "token", "key")
DROP_PATTERN = r"pass(word|wd|phrase)|secret|token|api[-_]?key|(shared|signing|private|webhook)[-_]?key"

EFFECTS = {
    "pandadoc_create_contact": "Adds one contact to the workspace contact list. Undo: delete the contact.",
    "pandadoc_update_contact": "Overwrites the given fields of one contact; other fields are kept. The old values are not kept.",
    "pandadoc_delete_contact": "Permanently deletes one contact; it cannot be restored.",
    "pandadoc_update_workspace_privacy_settings": "Changes the AI privacy settings of a workspace for every member; only fields "
                                                  "you send change. Previous values are not kept; set them back to undo.",
    "pandadoc_create_workspace": "Creates a workspace and adds the caller as Admin. Undo: deactivate the workspace.",
    "pandadoc_deactivate_workspace": "Deactivates the workspace and removes all members; PandaDoc documents no way to "
                                     "reactivate it through the API, treat it as not recoverable.",
    "pandadoc_create_user": "Creates an organization user with a license and workspace roles; may send emails to the user "
                            "and workspace admins (notify_user, notify_ws_admins). Undo: remove the user's memberships.",
    "pandadoc_create_member": "Adds an existing user to a workspace with a role; may send emails. Undo: delete the member.",
    "pandadoc_delete_member": "Removes the member from the workspace (the user stays in the organization). Re-add with "
                              "create member; documents they owned are not restored by this tool.",
    "pandadoc_update_member_role": "Changes the member's role in the workspace, which changes what they can do. Set the old "
                                   "role again to undo.",
    "pandadoc_update_workspace": "Overwrites the workspace name and/or branding with the given values. Old values are not kept.",
    "pandadoc_create_member_token": "Issues a new access token for a member; it stays valid until it expires.",
    "pandadoc_create_api_key": "Creates a new API key for the workspace; it works until revoked in PandaDoc (no revoke tool here).",
    "pandadoc_create_access_token": "OAuth 2.0 token exchange: issues (or refreshes) an access_token and refresh_token for a user; "
                                    "the request body holds client_secret, which is never echoed or logged. Tokens stay valid until they expire.",
}
