"""HTTP security, token enforcement, and static cache middleware."""

from __future__ import annotations

import hmac
import os

from fastapi import Request
from fastapi.responses import JSONResponse

DESKTOP_TOKEN_HEADER = "X-WeCanFindIntern-Token"

DESKTOP_CSP = (
    "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; "
    "img-src 'self' data:; connect-src 'self'; media-src 'self' blob:; "
    "font-src 'self'; object-src 'none'; base-uri 'none'; form-action 'self'; "
    "frame-ancestors 'none'"
)


async def apply_frontend_and_security_headers(
    request: Request, call_next, *, expected_token: str | None = None
):
    token = expected_token if expected_token is not None else os.getenv("WCFI_DESKTOP_TOKEN")
    if token:
        provided = request.headers.get(DESKTOP_TOKEN_HEADER, "")
        if not hmac.compare_digest(provided, token):
            return JSONResponse(
                status_code=401,
                content={"detail": "Desktop authentication required."},
            )
    response = await call_next(request)
    path = request.url.path
    response.headers["Content-Security-Policy"] = DESKTOP_CSP
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "no-referrer"
    if path in ("/", "/index.html"):
        response.headers["Cache-Control"] = "no-store"
    elif path.startswith("/assets/") and response.status_code == 200:
        response.headers["Cache-Control"] = "public, max-age=31536000, immutable"
    elif path.startswith("/geo/") or path in (
        "/icons.svg",
        "/mark.svg",
        "/appearance.js",
        "/licenses.txt",
    ):
        response.headers["Cache-Control"] = "public, max-age=300"
    return response
