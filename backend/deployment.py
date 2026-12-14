"""Hosted demo controls for the same-origin HTTPS deployment."""
import os
from urllib.parse import urlsplit

from fastapi import HTTPException
from starlette.concurrency import run_in_threadpool
from starlette.responses import JSONResponse

from . import auth, public_portal, store


def enabled():
    return os.getenv("PULSEROUTE_HOSTED_DEMO") == "1"


def validate_configuration():
    if not enabled():
        return
    origin = os.getenv("PULSEROUTE_PUBLIC_ORIGIN", "")
    url = urlsplit(origin)
    if (url.scheme != "https" or not url.hostname or url.username or url.password
            or origin != f"https://{url.netloc}"):
        raise RuntimeError("Hosted demo requires an exact HTTPS public origin.")
    if os.getenv("PULSEROUTE_SECURE_COOKIE") != "1" or not store.DATABASE_URL:
        raise RuntimeError("Hosted demo requires secure cookies and PostgreSQL.")
    dsn = urlsplit(store.DATABASE_URL)
    if dsn.scheme not in {"postgres", "postgresql"} or not dsn.hostname:
        raise RuntimeError("Hosted demo requires a PostgreSQL connection URL.")


async def guard(request, call_next):
    path = request.url.path.rstrip("/")
    if request.method == "POST" and path == "/api/public/reports":
        body = bytearray()
        async for chunk in request.stream():
            if len(body) + len(chunk) > 3_000_000:
                return JSONResponse({"detail": "Report exceeds the upload limit."}, status_code=413)
            body.extend(chunk)
        # Starlette's middleware forwards the cached body to the downstream request.
        request._body = bytes(body)
    if not enabled() or not path.startswith("/api/"):
        return await call_next(request)

    if request.method not in {"GET", "HEAD", "OPTIONS"}:
        if request.headers.get("origin") != os.getenv("PULSEROUTE_PUBLIC_ORIGIN"):
            return JSONResponse({"detail": "Open the official PulseRoute website and try again."}, status_code=403)
        if (path in {"/api/public/register", "/api/public/register/verify"}
                and os.getenv("PULSEROUTE_PUBLIC_SIGNUP") != "1"):
            return JSONResponse({"detail": "Public registration is currently closed. Contact the project administrator for access."}, status_code=403)
        if path in {"/api/public/reports", "/api/public/extract", "/api/help/public/chat"}:
            user = await run_in_threadpool(auth.optional_user, request.cookies.get(auth.COOKIE))
            if (user and user["role"] != "public") or (not user and path == "/api/help/public/chat"):
                return JSONResponse({"detail": "Sign in with your public account to continue."}, status_code=403)
        if path == "/api/auth/login":
            try:
                # The reverse proxy can group users under one address. Keep a
                # conservative shared budget without trusting client IP headers.
                await run_in_threadpool(public_portal.limit, request, "hosted-login", 40)
            except HTTPException as error:
                return JSONResponse({"detail": error.detail}, status_code=error.status_code, headers=error.headers)

    response = await call_next(request)
    response.headers["Cache-Control"] = "no-store"
    return response
