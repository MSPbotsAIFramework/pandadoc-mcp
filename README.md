# pandadoc-mcp

MCP server for [PandaDoc](https://www.pandadoc.com/) — create, send, and track proposals and
contracts from an Agent. Built for the MSPbots Agent platform as a stateless Streamable HTTP
MCP service (see "MSPbots Connector" below for what that platform is).

- **Transport**: MCP Streamable HTTP (`POST /mcp`), stateless — no session affinity required.
- **Tech stack**: Python 3.12, FastMCP, httpx, uvicorn.
- **License**: Apache-2.0.

## What it does

Six tools cover the create / send / track workflow against PandaDoc's public REST API
(`https://developers.pandadoc.com/reference/`):

| Tool | What it does |
|---|---|
| `pandadoc_list_templates` | List templates visible to the connected account, optionally filtered by name or folder. |
| `pandadoc_create_document` | Create a new document (proposal/contract) from a template, with recipients and merge-field values. |
| `pandadoc_send_document` | Send a drafted (`document.draft`) document to its recipients for review/signature. |
| `pandadoc_list_documents` | List existing documents, optionally filtered by status or a search term. |
| `pandadoc_get_document_status` | Cheap poll: a document's current status and a few date fields, no recipient/pricing detail. |
| `pandadoc_get_document_details` | Per-recipient progress (viewed/signed/declined, when) and the pricing grand total for one document. |

Not in v1 (see `docs/tickets/PRD-21287.md` "Decisions made by DEV01" for why): building a
document from scratch or from an uploaded PDF (template-based creation only), OAuth2 login
(static API-Key auth only), downloading the signed PDF's binary content, voiding/deleting/
updating a document, and webhook/event subscriptions.

---

<div align="center">

## MSPbots Connector

**The MCP Gateway built for MSPs: visible, controlled, and your data stays where it belongs.**

[**Get started at connect.mspbots.ai →**](https://connect.mspbots.ai)

</div>

---

MSPbots Connector gives your AI clients one MCP URL to reach your entire MSP stack (RMM, PSA, documentation, security, finance), and gives you control over who can call which tool and a record of everything that was called.

**Hosted service: [connect.mspbots.ai](https://connect.mspbots.ai)** · Free to use.

### Why Connector

![MSPbots Connector](https://stgoss.mspbots.ai/files/mcp/mspbots-mcp.png)

| | |
|---|---|
| **Visible** | Every tool call is logged: who, which vendor, when. Usage dashboard, CSV export, SIEM streaming. |
| **Controlled** | Role-based, per-tool allowlist. Deny by default. |
| **Protected** | Credentials encrypted per record. AI clients never see your vendor passwords or tokens. |
| **MSP-native** | Built for the MSP stack only: RMM, PSA, documentation, security, finance. |

### Quick start

1. **Sign up** at [connect.mspbots.ai](https://connect.mspbots.ai).
2. **Connect your vendors.** Pick from 150+ connectors and authorize each one on the vendor's own page, or bring your own API keys. No extra vendor accounts needed.
3. **Set access.** Create roles and decide which tools each role may call. Nothing is allowed until you allow it.
4. **Add your MCP URL to your AI client.** Copy the URL from your Connector dashboard into Claude, ChatGPT, Cursor, VS Code, Gemini, Codex, or any MCP-capable client.
5. **Ask your AI to do real work**, and watch every call appear in the audit log.

### Features

**Unified gateway**
- One MCP URL for all your AI clients
- 150+ connectors across the MSP stack
- Custom MCP servers supported, free
- Authorization happens on each vendor's own page; the AI never sees passwords or tokens
- Bring your own credentials: use the vendor API keys you already have
- Multiple accounts per app; connect once, reuse across AI clients
- Tool search: finds the right action for the task
- One sign-in; vendor credentials are injected behind the scenes and OAuth tokens refresh automatically

**Visibility**
- Audit log for every tool call (who, which vendor, when)
- Usage dashboard: call volume, top vendors, error rate, per-user activity
- Export audit logs to CSV, or stream to Loki, Graylog, or LogScale (SIEM)
- Optional recording of tool arguments and result summaries (off by default, enabled per organization)

**Control**
- Per-role, per-tool allowlist, deny by default
- owner / admin / member roles
- SCIM provisioning with Entra ID, Okta, JumpCloud, and Google Workspace

**Security**
- Credentials encrypted one record at a time (AES-256-GCM, per-record key)
- AI clients authenticate with OAuth 2.1 + PKCE
- Vendor responses are scanned for prompt-injection patterns and returned as structured data. This is one layer of defense, not a guarantee against every attack.
- Static egress IP for customer firewall and API allowlisting

### Pricing

**Free.**

Links: [connect.mspbots.ai](https://connect.mspbots.ai) · [mspbots.ai](https://mspbots.ai)

---

## Authentication headers

Every `/mcp` request must carry the caller's own PandaDoc API key in a header — this service
never reads a credential from an environment variable or a config file:

| Header | Required | Meaning |
|---|---|---|
| `X-PandaDoc-Api-Key` | Yes | PandaDoc API key, generated in the PandaDoc Developer Dashboard → API keys. Sandbox keys are self-service on any plan; production keys require PandaDoc Sales approval. |

Missing the header returns `401` with a body naming `X-PandaDoc-Api-Key` as required.

## Running locally

```bash
cp .env.example .env   # no credential goes in here — see "Authentication headers" above
uv sync
uv run python -m pandadoc_mcp
```

Then, with a real or placeholder PandaDoc API key:

```bash
curl -X POST http://localhost:8080/mcp \
  -H 'Content-Type: application/json' \
  -H 'Accept: application/json, text/event-stream' \
  -H 'X-PandaDoc-Api-Key: <your-key>' \
  -d '{"jsonrpc":"2.0","id":1,"method":"tools/list"}'
```

Or via Docker:

```bash
docker build --platform linux/amd64 -t pandadoc-mcp:dev .
docker compose up
```

## Development

```bash
uv sync
uv run pytest
uv run ruff check .
```

## License

Apache-2.0 · Copyright MSPbots.ai
