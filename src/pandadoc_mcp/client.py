"""Thin httpx client for the PandaDoc public API (https://developers.pandadoc.com/reference/).

One PandaDocClient is created per request (see server.py's client_factory); the
API key always comes from the request-scoped ContextVar in middleware.py, never
from Settings or the environment (SOP §3.1).
"""

import asyncio
import json

import httpx

from .config import Settings
from .middleware import get_api_key

CONNECT_TIMEOUT = 5.0
READ_TIMEOUT = 30.0
MAX_ATTEMPTS = 3
RETRYABLE_STATUS = {429, 500, 502, 503, 504}


class PandaDocError(Exception):
    """Raised for any non-2xx PandaDoc response or network failure.

    status_code is 0 for network-level failures (timeout, connection error)
    so callers can map it the same way they map a 5xx (upstream_error).
    """

    def __init__(self, status_code: int, message: str):
        self.status_code = status_code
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
        try:
            body = resp.json()
        except ValueError:
            return resp.text or f"HTTP {resp.status_code}"
        if isinstance(body, dict):
            return str(body.get("info_message") or body.get("detail") or body)
        return str(body)

    async def _request(
        self, method: str, path: str, *, params: dict | None = None, json_body: dict | None = None
    ) -> dict:
        url = f"{self._base_url}{path}"
        headers = self._headers()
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
    Returns only the response body. Reads are retried on 429/5xx like PandaDocClient; writes are never replayed
    after a 5xx or a network error (the change may already be applied) and are retried only on 429.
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
        headers: dict[str, str] | None = None,
        **_unused,
    ):
        if _unused or not path.startswith("/"):
            raise PandaDocError(400, "Unsupported request shape")
        api_key = get_api_key()
        if not api_key:
            raise PandaDocError(401, "No PandaDoc API key in the current request context.")
        hdrs = {**(headers or {}), "Authorization": f"API-Key {api_key}"}
        if json_body is not None:
            hdrs["Content-Type"] = "application/json"
        retryable = RETRYABLE_STATUS if method.upper() == "GET" else {429}
        async with httpx.AsyncClient(timeout=self._timeout) as client:
            for attempt in range(MAX_ATTEMPTS):
                try:
                    resp = await client.request(
                        method, f"{self._origin}{path}", headers=hdrs, params=params or None, json=json_body
                    )
                except httpx.TimeoutException as exc:
                    if method.upper() == "GET" and attempt < MAX_ATTEMPTS - 1:
                        await asyncio.sleep(2**attempt)
                        continue
                    raise PandaDocError(0, f"Timed out calling PandaDoc: {exc}") from exc
                except httpx.HTTPError as exc:
                    raise PandaDocError(0, f"Network error calling PandaDoc: {exc}") from exc
                if resp.status_code in retryable and attempt < MAX_ATTEMPTS - 1:
                    retry_after = resp.headers.get("Retry-After")
                    try:
                        delay = float(retry_after) if retry_after else float(2**attempt)
                    except ValueError:
                        delay = float(2**attempt)
                    await asyncio.sleep(delay)
                    continue
                if resp.status_code >= 400:
                    raise PandaDocError(resp.status_code, PandaDocClient._error_message(resp))
                if resp.status_code == 204 or not resp.content:
                    return None
                try:
                    return resp.json()
                except ValueError:
                    return {"text": resp.text[:2000]}
        raise PandaDocError(0, "PandaDoc call failed")  # pragma: no cover
