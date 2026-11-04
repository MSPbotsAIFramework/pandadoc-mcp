# PRD-21287 · Code review

## Round 1 · 2026-11-04 · reviewed a4a6730 (base 2bdedfe)

Verdict: approved

### Scope

Entire diff `origin/main...a4a6730` (21 files, 2664 insertions, 0 deletions per `git diff --stat`):
this is the first version of a greenfield repo (`MSPbotsAIFramework/pandadoc-mcp` had exactly one
prior commit, a two-line README scaffold), so the full diff is in scope.

### Findings

No must-fix findings.

1. [suggestion] `pyproject.toml:33` (`[dependency-groups].dev`) — `respx` is declared as a dev
   dependency (named in the tech design's "Reuse & cleanup" section) but is never imported or used
   anywhere in `tests/`. All of `tests/test_tools.py` mocks at the `PandaDocClient` interface
   (`FakeClient`), so the real httpx request path in `src/pandadoc_mcp/client.py:65-106` — the
   retry/backoff loop on 429/5xx, `Retry-After` handling, `_clean`, and the non-JSON-body branch of
   `_error_message` — has no automated test coverage. The only thing that exercises that code is the
   one live manual smoke check recorded in "Self-test" (an invalid placeholder key against the real
   PandaDoc API, confirming the 401/unauthorized path end-to-end). Not a blocker: that live check does
   confirm the base URL, the `Authorization: API-Key` header format and the primary error-mapping path
   work, and none of AC1–AC9 specifically requires asserting retry behavior. Worth a follow-up: either
   add an httpx-level test with `respx` for the 429/`Retry-After` retry path, or drop the unused
   dependency.
2. [suggestion] `src/pandadoc_mcp/tools.py:182` — `pandadoc_list_documents`'s `@mcp.tool` annotation
   sets only `readOnlyHint: True`; the other three read-only tools
   (`pandadoc_list_templates`, `pandadoc_get_document_status`, `pandadoc_get_document_details`) also
   set `idempotentHint: True`. Listing is idempotent too; the omission is an inconsistency, not a
   functional defect (nothing downstream currently branches on this hint for this tool).

### Verification performed

- **Gates re-run independently** (this machine also lacks `uv`/Python 3.12, so the same container
  approach the dev leg used was reused): inside a fresh `python:3.12-slim` container —
  `pip install -q uv && uv sync` (resolved 46 packages) → `uv run pytest -q` → **19 passed, 0 failed**
  (matches the `[DEV · PRD-21287]` stub's count) → `uv run ruff check .` → **All checks passed!**
- `grep -rnP '[\x{4e00}-\x{9fff}]' --exclude-dir=.git --exclude-dir=.venv .` → no output (no Chinese
  characters anywhere in the repo).
- README "MSPbots Connector" section (`README.md:32-102`) diffed against
  `~/.claude/skills/vendor-mcp-development/reference/readme-connector-section.md` → byte-identical.
- `docker build` not re-run (already verified by the dev leg with `podman build`/`docker build
  --platform linux/amd64`); `Dockerfile` read and confirmed multi-stage, non-root user (`pandadoc`,
  uid 1001), `curl` installed for the `HEALTHCHECK`, `EXPOSE 8080`.
- Read every changed source file (`src/pandadoc_mcp/{client,middleware,config,server,tools,
  __main__}.py`, `tests/test_tools.py`, `tests/test_middleware.py`) against the tech design's "Data &
  API contract" and the vendor-mcp-development SOP's A3/A4/A5 checklists:
  - Credential read only from `X-PandaDoc-Api-Key` request header, never from `Settings`/env
    (`client.py:42-47`, `config.py:4-10`) — confirmed.
  - Request-level isolation via `contextvars.ContextVar` with `set`/`reset` in `finally`
    (`middleware.py:18-63`) — confirmed; no module-level or global credential state anywhere in the
    service.
  - Missing header → 401 with the required-header body before the MCP handler runs
    (`middleware.py:47-57`) — confirmed by `tests/test_middleware.py` and the dev leg's live smoke
    check.
  - Structured error envelope `{"error":{"code","message","retryable"}}` with the fixed code
    vocabulary, no tool raises (`tools.py:47-50`) — confirmed; status→code mapping (`tools.py:23-31`)
    matches PandaDoc's documented 409 "wrong document state" behavior cited for AC4/TC6.
  - `stateless_http=True`, DNS-rebinding protection off, lifespan explicitly propagated through
    `Mount()` (`server.py:26-59`) — confirmed, and independently verified live by the dev leg
    (`tools/list` with no prior `initialize` returned 200, not the stateful-session 400).
  - Token economy: `list_*` tools cap at 100, response serialized compact/non-ASCII-escaped with a
    20000-char ceiling and an explicit over-limit error instead of truncating silently
    (`tools.py:14-16,34-44`) — confirmed.
  - `.env`/`.venv` excluded from both `.gitignore` and `.dockerignore`; `.env.example` contains no
    credential, only non-secret transport/base-URL config — confirmed.
- Cross-checked all 9 ACs against `docs/tickets/PRD-21287.ac.json`: every AC has at least one `pass`
  case with a pytest node id as evidence; `TC1b`/`TC14b` are recorded `untested` with "needs a real
  vendor account", consistent with `references/mcp-track.md` §2.5 (not a blocker for `6b` or the INT
  publish).
- Change list in the tech design vs. the actual diff: every file in the "Change list" table exists at
  the path specified; no files changed outside that list other than the two housekeeping docs
  (`docs/tickets/PRD-21287.md`, `.ac.json`) and the lockfile (`uv.lock`), all expected.
- No gateway changes (`mcp-service-gateway` untouched, nothing in this diff touches a control-plane
  repo) — consistent with the design's "no gateway changes needed" conclusion.

Status: frozen @ a4a6730
