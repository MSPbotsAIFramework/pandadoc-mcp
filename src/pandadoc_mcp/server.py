"""FastMCP app factory: stateless HTTP MCP endpoint + a local /health probe."""

import importlib

from mcp.server.fastmcp import FastMCP
from mcp.server.transport_security import TransportSecuritySettings
from starlette.applications import Starlette
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.routing import Mount, Route

from . import tools
from .client import GeneratedClient, PandaDocClient
from .config import Settings, get_settings
from .middleware import CredentialMiddleware

_GENERATED_MODULES = (
    "gen_catalog_and_quotes",
    "gen_document_components",
    "gen_documents",
    "gen_platform_development",
    "gen_signing_services",
    "gen_templates_and_content",
    "gen_workspaces_and_users",
)

INSTRUCTIONS = (
    "PandaDoc connector for creating, sending, and tracking proposals and contracts. "
    "Typical flow: pandadoc_list_templates to find a template, pandadoc_create_document "
    "to draft a document from it, pandadoc_get_document_status to wait for it to leave "
    "document.uploaded and reach document.draft, then pandadoc_send_document to send it "
    "to its recipients. Afterwards, pandadoc_get_document_status or "
    "pandadoc_get_document_details answer 'where is this proposal/contract right now'. "
    "pandadoc_list_documents finds existing documents by status or name."
)


def create_mcp_server(settings: Settings, check_grant=None) -> FastMCP:
    mcp = FastMCP(
        name="pandadoc-mcp",
        instructions=INSTRUCTIONS,
        stateless_http=True,
        # The service runs behind mcp-gateway on an internal network and is
        # never exposed directly, so the proxy-forwarded Host is expected to
        # differ from localhost; DNS-rebinding protection would reject it
        # with 421 (SOP §7).
        transport_security=TransportSecuritySettings(enable_dns_rebinding_protection=False),
    )
    tools.register(mcp, lambda: PandaDocClient(settings))
    # Spec-generated tools: every one needs an explicit grant (_meta.requiresExplicitGrant) and none is
    # registered unless the platform supplies check_grant.
    for mod in _GENERATED_MODULES:
        importlib.import_module(f"{__package__}.{mod}.generated").register(
            mcp, lambda: GeneratedClient(settings), check_grant=check_grant
        )
    return mcp


def build_app(settings: Settings | None = None, check_grant=None) -> Starlette:
    settings = settings or get_settings()
    mcp = create_mcp_server(settings, check_grant)

    async def health(_: Request) -> JSONResponse:
        # Pure local probe: never calls the PandaDoc API, so an outage there
        # cannot make this container get killed as unhealthy (SOP §1.1).
        return JSONResponse({"status": "ok"})

    mcp_app = mcp.streamable_http_app()
    guarded = CredentialMiddleware(mcp_app)

    return Starlette(
        routes=[Route("/health", health), Mount("/", app=guarded)],
        # Mount() does not run a sub-app's lifespan, so the streamable-http
        # session manager's task group would never start ("Task group is
        # not initialized"). Propagate the MCP app's lifespan explicitly
        # (SOP §7).
        lifespan=lambda app: mcp_app.router.lifespan_context(app),
    )
