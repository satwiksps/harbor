"""Serve the built console and the MCP endpoint from one address."""

from pathlib import Path

from starlette.exceptions import HTTPException
from starlette.responses import JSONResponse
from starlette.staticfiles import StaticFiles

PAGE_HEADERS = {
    "Content-Security-Policy": (
        "default-src 'self'; script-src 'self'; style-src 'self'; font-src 'self'; "
        "img-src 'self' data:; connect-src 'self'; object-src 'none'; base-uri 'self'; "
        "frame-ancestors 'none'; form-action 'self'"
    ),
    "X-Frame-Options": "DENY",
    "Cache-Control": "no-cache",
}
PACKAGE = Path(__file__).parent


def find_console(configured: str = "") -> Path | None:
    """The image ships the console inside the package; a checkout has it in dashboard/dist."""
    candidates = [Path(configured)] if configured else [
        PACKAGE / "console_dist",
        PACKAGE.parent / "dashboard" / "dist",
    ]
    return next((path for path in candidates if (path / "index.html").is_file()), None)


class Frontend:
    def __init__(self, mcp_app, directory: Path | None):
        self.mcp_app = mcp_app
        self.files = StaticFiles(directory=directory) if directory else None

    async def __call__(self, scope, receive, send):
        path = scope["path"]
        if path.rstrip("/") == "/mcp":
            return await self.mcp_app(scope, receive, send)
        response = await self.respond(path, scope)
        await response(scope, receive, send)

    async def respond(self, path, scope):
        # Programs ask for these. A console page would only confuse them.
        if path == "/api" or path.startswith(("/api/", "/oauth/", "/.well-known/")):
            return JSONResponse({"detail": "Not found"}, 404)
        if scope["method"] not in {"GET", "HEAD"}:
            return JSONResponse({"detail": "Method not allowed"}, 405, {"Allow": "GET, HEAD"})
        if not self.files:
            return JSONResponse(
                {"detail": "The console is not built. Run npm run build in dashboard/."}, 503
            )
        name = path.strip("/") or "index.html"
        try:
            response = await self.files.get_response(name, scope)
        except HTTPException as exc:
            # Page addresses such as /setup belong to the console. Missing files do not.
            if exc.status_code != 404 or "." in name.rsplit("/", 1)[-1]:
                return JSONResponse({"detail": "Not found"}, exc.status_code)
            name = "index.html"
            response = await self.files.get_response(name, scope)
        if name.startswith("assets/"):
            # Build output has a content hash in its name.
            response.headers["Cache-Control"] = "public, max-age=31536000, immutable"
        else:
            for header, value in PAGE_HEADERS.items():
                response.headers[header] = value
        return response
