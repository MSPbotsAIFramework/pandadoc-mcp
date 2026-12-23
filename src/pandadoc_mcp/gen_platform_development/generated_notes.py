"""Vendor wording and hooks for the platform-development tools (read by generated.py)."""
UNTESTED = True

# The webhook shared key signs every delivery. Only the two tools in SECRET_TOOLS return it; it and credentials that may sit in logged requests are never returned.
# Logged and delivered request/response bodies and headers are raw text that can embed such values, so they are withheld too.
DROP_FIELDS = ("shared_key", "sharedkey", "authorization", "api_key", "apikey", "access_token", "token",
               "secret", "password", "headers", "request_headers", "response_headers",
               "body", "request_body", "response_body")
DROP_PATTERN = r"shared[_-]?key|secret|token|passw|api[_-]?key|authorization|signing"

# Create returns the new shared key once; regenerating returns a new one. List/details never return it.
SECRET_TOOLS = frozenset(("pandadoc_create_webhook_subscription", "pandadoc_update_webhook_subscription_shared_key"))

# GET /public/v2/logs `search` matches inside logged requests, so it could confirm withheld text; it is not offered.
PAGING_PARAMS = (("count", "page"),)

EFFECTS = {
    "pandadoc_list_logs_v2": "Returns API request log entries (URLs, methods, status codes); request/response bodies and headers are withheld.",
    "pandadoc_details_log_v2": "Returns one API log entry (URL, method, status); request/response bodies, headers and credentials are withheld.",
    "pandadoc_list_webhook_subscriptions": "Returns webhook subscriptions (name, URL, triggers); the shared key is withheld.",
    "pandadoc_details_webhook_subscription": "Returns one webhook subscription; the shared key is withheld.",
    "pandadoc_list_webhook_events": "Returns webhook delivery events with their payloads; keys named like secrets, tokens or headers are withheld. Use count and page for the next page.",
    "pandadoc_details_webhook_event": "Returns one webhook delivery event with its payload; keys named like secrets, tokens or headers are withheld.",
    "pandadoc_create_webhook_subscription": "Creates a new webhook subscription that sends PandaDoc events to the given URL. "
                                            "Not idempotent: running it twice creates two subscriptions. Undo by deleting the subscription. "
                                            "PandaDoc generates a shared key for it and the answer includes that key, so store it for the receiver.",
    "pandadoc_update_webhook_subscription": "Changes the fields given (active, name, payload, triggers, url) on one subscription; "
                                            "the previous values are not kept, so note them first. Changing the URL redirects event deliveries.",
    "pandadoc_delete_webhook_subscription": "Permanently deletes the subscription; it cannot be recovered, deliveries stop at once "
                                            "and it has to be created again (with a new shared key).",
    "pandadoc_update_webhook_subscription_shared_key": "Regenerates the shared key; the old key stops working at once and every call gives a new one. "
                                                       "The answer includes the new key; update the receiver with it, or deliveries will fail signature checks.",
}
NOT_IDEMPOTENT = ("pandadoc_update_webhook_subscription_shared_key",)
ADDITIVE = ("pandadoc_create_webhook_subscription",)
