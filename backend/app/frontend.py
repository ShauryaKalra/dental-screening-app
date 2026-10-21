"""Serves the built single-page app from the same origin as the API, so one container is the whole product, CORS is not
needed, and the security headers cover the pages as well as the API. Off unless SERVE_FRONTEND=true."""
from pathlib import Path

from fastapi import FastAPI
from fastapi.responses import FileResponse

IMMUTABLE = "public, max-age=31536000, immutable"       # Vite names built assets by content hash
REVALIDATE = "no-cache"


def mount_frontend(app: FastAPI, directory: Path, api_error) -> None:
    root = Path(directory).resolve()
    index = root / "index.html"
    if not index.is_file():
        raise RuntimeError(f"SERVE_FRONTEND is on but {index} does not exist. Run `npm run build` in frontend/ first.")

    @app.api_route("/{path:path}", methods=["GET", "HEAD"], include_in_schema=False)      # HEAD too: uptime checks and proxies use it
    def spa(path: str):
        if path == "api" or path.startswith("api/"):
            return api_error(404, "not_found", "No such route.")
        target = (root / path).resolve()                 # resolve first, then check, so ../ and symlinks cannot escape the folder
        if path and target.is_file() and target.is_relative_to(root):
            return FileResponse(target, headers={"Cache-Control": IMMUTABLE if path.startswith("assets/") else REVALIDATE})
        return FileResponse(index, headers={"Cache-Control": REVALIDATE})      # any other path is a page of the app
