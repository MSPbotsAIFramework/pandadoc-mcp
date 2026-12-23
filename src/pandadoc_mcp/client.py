"""Thin httpx client for the PandaDoc public API (https://developers.pandadoc.com/reference/).

One PandaDocClient is created per request (see server.py's client_factory); the
API key always comes from the request-scoped ContextVar in middleware.py, never
from Settings or the environment (SOP §3.1).
"""

import asyncio
import json
import re

import httpx

from .config import Settings
from .middleware import get_api_key

CONNECT_TIMEOUT = 5.0
READ_TIMEOUT = 30.0
MAX_ATTEMPTS = 3
TOKEN_PATH = "/oauth2/access_token"
RETRYABLE_STATUS = {429, 500, 502, 503, 504}


UNKNOWN = (
    "Result unknown: the change may already have been carried out. "
    "Check in PandaDoc first; do not run it again before that."
)
NOT_RUN = (
    "Not carried out: PandaDoc is rate limiting (HTTP 429). Nothing was changed. "
    "Wait a moment, then it can be sent again."
)


SENSITIVE_KEY = re.compile(r"token|secret|key|password|link|url|authorization", re.I)
_SENSITIVE_TEXT = re.compile(
    r"(?i)\b([\w-]*(?:token|secret|key|password|link|url|authorization)[\w-]*)(\s*[=:]\s*)(?:Bearer\s+|API-Key\s+)?[^\s,;&\"']+"
)
_URL_TEXT = re.compile(r"https?://\S+")
MAX_ERROR_CHARS = 500
MAX_TEXT_CHARS = 2000
BINARY_TYPES = ("application/pdf", "zip", "octet-stream", "officedocument", "msword", "application/docx")


def _redact(value):
    if isinstance(value, dict):
        return {k: "[redacted]" if SENSITIVE_KEY.search(str(k)) else _redact(v) for k, v in value.items()}
    if isinstance(value, list):
        return [_redact(v) for v in value]
    if isinstance(value, str):
        return _URL_TEXT.sub("[redacted]", _SENSITIVE_TEXT.sub(r"\1\2[redacted]", value))
    return value


def error_text(resp: httpx.Response) -> str:
    """Error wording for a response. Only 4xx carries the vendor's reason (redacted, capped);
    every other status is reported by number only."""
    status = resp.status_code
    if not 400 <= status < 500:
        return f"HTTP {status}"
    try:
        body = resp.json()
    except ValueError:
        text = resp.text.strip()
        return str(_redact(text))[:MAX_ERROR_CHARS] if text else f"HTTP {status}"
    if isinstance(body, dict):
        msg = body.get("info_message") or body.get("detail")
        if msg is None:
            msg = json.dumps(_redact(body), ensure_ascii=False)
    else:
        msg = json.dumps(_redact(body), ensure_ascii=False)
    if not isinstance(msg, str):
        msg = json.dumps(_redact(msg), ensure_ascii=False)
    return str(_redact(msg))[:MAX_ERROR_CHARS]


class PandaDocError(Exception):
    """Raised for any non-2xx PandaDoc response or network failure.

    status_code is 0 for network-level failures (timeout, connection error)
    so callers can map it the same way they map a 5xx (upstream_error).
    """

    def __init__(self, status_code: int, message: str, *, unknown: bool = False):
        self.status_code = status_code
        # True for a change whose outcome is not known (it may have been applied).
        self.unknown = unknown
        super().__init__(f"PandaDoc API error {status_code}: {message}")


class PandaDocClient:
    def __init__(self, settings: Settings):
        self._base_url = settings.base_url.rstrip("/")
        self._timeout = httpx.Timeout(
            connect=CONNECT_TIMEOUT, read=READ_TIMEOUT, write=READ_TIMEOUT, pool=READ_TIMEOUT
        )

    def _headers(self) -> dict[str, str]:
        api_key = get_api_key()
        if not api_key:
            # Defensive only: CredentialMiddleware already rejects requests
            # without the header before any tool runs.
            raise PandaDocError(401, "No PandaDoc API key in the current request context.")
        return {"Authorization": f"API-Key {api_key}", "Content-Type": "application/json"}

    @staticmethod
    def _clean(params: dict | None) -> dict:
        if not params:
            return {}
        return {k: v for k, v in params.items() if v is not None}

    @staticmethod
    def _error_message(resp: httpx.Response) -> str:
        return error_text(resp)

    async def _request(
        self, method: str, path: str, *, params: dict | None = None, json_body: dict | None = None
    ) -> dict:
        url = f"{self._base_url}{path}"
        headers = self._headers()
        if method.upper() != "GET":
            return await self._write_once(method, url, headers, json_body)
        params = self._clean(params)
        last_error: Exception | None = None

        # One client per call keeps this method self-contained and safe to
        # retry; a single request never does more than a handful of attempts
        # and each attempt reuses its own pooled connection (SOP §5).
        async with httpx.AsyncClient(timeout=self._timeout) as client:
            for attempt in range(MAX_ATTEMPTS):
                try:
                    resp = await client.request(
                        method, url, headers=headers, params=params, json=json_body
                    )
                except httpx.TimeoutException as exc:
                    last_error = exc
                    if attempt == MAX_ATTEMPTS - 1:
                        raise PandaDocError(0, f"Timed out calling PandaDoc: {exc}") from exc
                    await asyncio.sleep(2**attempt)
                    continue
                except httpx.HTTPError as exc:
                    raise PandaDocError(0, f"Network error calling PandaDoc: {exc}") from exc

                if resp.status_code in RETRYABLE_STATUS and attempt < MAX_ATTEMPTS - 1:
                    retry_after = resp.headers.get("Retry-After")
                    delay = float(retry_after) if retry_after else float(2**attempt)
                    await asyncio.sleep(delay)
                    continue

                if resp.status_code >= 400:
                    raise PandaDocError(resp.status_code, self._error_message(resp))

                if resp.status_code == 204 or not resp.content:
                    return {}
                return resp.json()

        # Unreachable in practice (the loop above always returns or raises),
        # kept only so the function has an explicit terminal branch.
        raise PandaDocError(0, f"PandaDoc call failed after {MAX_ATTEMPTS} attempts: {last_error}")

    async def _write_once(self, method: str, url: str, headers: dict, json_body: dict | None) -> dict:
        """A change is sent exactly once: no retry, no redirects. Anything but a clear
        answer is reported as an unknown outcome."""
        try:
            async with httpx.AsyncClient(timeout=self._timeout, follow_redirects=False) as client:
                resp = await client.request(method, url, headers=headers, json=json_body)
        except httpx.HTTPError:
            raise PandaDocError(0, UNKNOWN, unknown=True) from None
        status = resp.status_code
        if status == 429:
            raise PandaDocError(429, NOT_RUN)
        if 400 <= status < 500 and status != 408:
            raise PandaDocError(status, self._error_message(resp))
        if not 200 <= status < 300:  # 3xx, 408, 5xx
            raise PandaDocError(status, UNKNOWN, unknown=True)
        try:
            data = resp.json() if resp.content.strip() else None
        except ValueError:
            data = None
        if not isinstance(data, dict):  # empty, 204 or not JSON: no confirmation
            raise PandaDocError(status, UNKNOWN, unknown=True)
        return data

    async def get(self, path: str, params: dict | None = None) -> dict:
        return await self._request("GET", path, params=params)

    async def post(self, path: str, json_body: dict | None = None) -> dict:
        return await self._request("POST", path, json_body=json_body)


def dumps(payload: dict) -> str:
    """Compact, non-ASCII-escaped JSON — token economy per SOP §2.5."""
    return json.dumps(payload, separators=(",", ":"), ensure_ascii=False)


class GeneratedClient:
    """Adapter for the spec-generated tools (gen_*/generated.py).

    Paths come from the OpenAPI spec and include /public/v1|v2|beta, so the request goes to the API origin.
    Returns only the response body. Reads are retried on 429/5xx like PandaDocClient; writes are sent once, never replayed
    and redirects are not followed.
    The API key comes from the request-scoped ContextVar only.
    """

    def __init__(self, settings: Settings):
        self._origin = settings.api_origin.rstrip("/")
        self._timeout = httpx.Timeout(
            connect=CONNECT_TIMEOUT, read=READ_TIMEOUT, write=READ_TIMEOUT, pool=READ_TIMEOUT
        )

    async def request(
        self,
        method: str,
        path: str,
        *,
        params: dict | None = None,
        json_body=None,
        form_body: dict | None = None,
        side_effect: bool = False,
        headers: dict[str, str] | None = None,
        **_unused,
    ):
        if _unused or not path.startswith("/"):
            raise PandaDocError(400, "Unsupported request shape")
        hdrs = dict(headers or {})
        if path == TOKEN_PATH:  # client credentials travel in the form body
            hdrs.pop("Authorization", None)
        else:
            api_key = get_api_key()
            if not api_key:
                raise PandaDocError(401, "No PandaDoc API key in the current request context.")
            hdrs["Authorization"] = f"API-Key {api_key}"
        data = None
        if form_body is not None:
            data = {k: v for k, v in form_body.items() if v is not None}
            hdrs["Content-Type"] = "application/x-www-form-urlencoded"
        elif json_body is not None:
            hdrs["Content-Type"] = "application/json"
        is_get = method.upper() == "GET" and not side_effect
        is_change = not is_get
        # Reads are retried on 429/5xx; a change (or a GET that triggers an action) is sent once.
        retryable = RETRYABLE_STATUS if is_get else set()
        async with httpx.AsyncClient(timeout=self._timeout, follow_redirects=False) as client:
            for attempt in range(MAX_ATTEMPTS):
                try:
                    resp = await client.request(
                        method, f"{self._origin}{path}", headers=hdrs, params=params or None,
                        json=json_body, data=data,
                    )
                except httpx.TimeoutException as exc:
                    if is_get and attempt < MAX_ATTEMPTS - 1:
                        await asyncio.sleep(2**attempt)
                        continue
                    raise PandaDocError(0, "Timed out calling PandaDoc", unknown=is_change) from exc
                except httpx.HTTPError as exc:
                    raise PandaDocError(0, "Network error calling PandaDoc", unknown=is_change) from exc
                if resp.status_code in retryable and attempt < MAX_ATTEMPTS - 1:
                    retry_after = resp.headers.get("Retry-After")
                    try:
                        delay = float(retry_after) if retry_after else float(2**attempt)
                    except ValueError:
                        delay = float(2**attempt)
                    await asyncio.sleep(delay)
                    continue
                st = resp.status_code
                if st >= 400 or (is_change and st >= 300):
                    unknown = is_change and (st >= 500 or 300 <= st < 400 or st == 408)
                    raise PandaDocError(st, error_text(resp), unknown=unknown)
                if side_effect:
                    try:
                        body = resp.json() if resp.content.strip() else None
                    except ValueError:
                        body = None
                    if not isinstance(body, dict):
                        raise PandaDocError(st, UNKNOWN, unknown=True)
                    return body
                if st == 204:
                    return None
                if not resp.content:
                    if is_change:  # an empty 200 to a change confirms nothing
                        raise PandaDocError(st, UNKNOWN, unknown=True)
                    return None
                try:
                    return resp.json()
                except ValueError:
                    if is_change:  # a change answered with something that is not JSON: no confirmation
                        raise PandaDocError(st, "Unexpected non-JSON answer", unknown=True) from None
                    ctype = resp.headers.get("content-type", "").split(";")[0].strip().lower()
                    if any(t in ctype for t in BINARY_TYPES):
                        return {"binary": True, "content_type": ctype, "size": len(resp.content),
                                "note": "binary file; not returned by this tool"}
                    return {"text": resp.text[:MAX_TEXT_CHARS]}
        raise PandaDocError(0, "PandaDoc call failed")  # pragma: no cover
