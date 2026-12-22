import sys

import uvicorn

from . import explicit
from .config import get_settings
from .server import build_app


def main() -> None:
    settings = get_settings()
    app = build_app(settings, check_grant=explicit.opened)
    print(
        f"pandadoc-mcp listening on http://{settings.mcp_http_host}:{settings.mcp_http_port}/mcp",
        file=sys.stderr,
    )
    uvicorn.run(app, host=settings.mcp_http_host, port=settings.mcp_http_port)


if __name__ == "__main__":
    main()
