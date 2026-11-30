"""Browser request safeguards and per-client rate limits for the public workshop."""

import os  # Read deployment-specific trust settings.
import time  # Bound each rate-limit window.
from urllib.parse import urlsplit  # Validate the optional public HTTPS origin.
from fastapi import HTTPException  # Return actionable throttling errors.
from starlette.datastructures import Headers, MutableHeaders  # Read and write HTTP headers safely.
from starlette.responses import JSONResponse  # Send early errors before parsing JSON.
from .storage import database  # Persist rate-limit buckets across restarts.

MAX_BODY = 256 * 1024  # The largest supported deck export fits inside 256 KiB.


def public_origin():
    origin = (
        os.getenv("PUBLIC_ORIGIN", "").strip().rstrip("/")
    )  # Older installations may omit the canonical URL.
    if origin:
        parsed = urlsplit(origin)  # Allow one HTTPS scheme and authority only.
        if (
            parsed.scheme != "https"
            or not parsed.hostname
            or parsed.username is not None
            or parsed.path
            or parsed.query
            or parsed.fragment
        ):
            raise ValueError("PUBLIC_ORIGIN must be an HTTPS origin such as https://cards.example.com")
        if os.getenv("COOKIE_SECURE", "true").lower() != "true":
            raise ValueError("A public HTTPS origin requires COOKIE_SECURE=true")
    if any(
        v.strip() in {"*", "0.0.0.0/0", "::/0"} for v in os.getenv("FORWARDED_ALLOW_IPS", "").split(",")
    ):
        raise ValueError("FORWARDED_ALLOW_IPS must identify the trusted reverse proxy")
    return origin.lower()  # Browser origins use case-insensitive hostnames.


def rate_limit(request, action, maximum, seconds):
    ip = (
        request.client.host if request.client else "unknown"
    )  # Uvicorn restores this only through a trusted peer.
    now = int(time.time())  # Anchor a fixed window at its first request.
    with database() as db:
        db.execute("BEGIN IMMEDIATE")  # Simultaneous requests share the same limit.
        db.execute(
            "DELETE FROM request_limits WHERE expires<=?", (now,)
        )  # Discard expired visitor addresses.
        row = db.execute(
            "SELECT used,expires FROM request_limits WHERE ip=? AND action=?", (ip, action)
        ).fetchone()
        if row and row["used"] >= maximum:
            raise HTTPException(
                429,
                "Too many requests. Please try again later.",
                headers={"Retry-After": str(row["expires"] - now)},
            )
        db.execute(
            """INSERT INTO request_limits(ip,action,used,expires) VALUES(?,?,1,?)
                      ON CONFLICT(ip,action) DO UPDATE SET used=used+1""",
            (ip, action, now + seconds),
        )  # Count the request.


class BrowserSecurity:
    def __init__(self, app):
        self.app = app  # Wrap the FastAPI application without changing route behavior.

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)  # Leave startup and shutdown events alone.
        headers = Headers(scope=scope)  # Use only ASGI's normalized transport and request headers.
        origin = scope["app"].state.origin  # Canonical public origin, if configured at deployment.
        path = scope["path"]  # Identify pages and APIs whose responses must stay private.

        async def secure_send(message):
            if message["type"] == "http.response.start":
                output = MutableHeaders(
                    scope=message
                )  # Add protections to ordinary responses and early errors.
                output["X-Content-Type-Options"] = "nosniff"
                output["Referrer-Policy"] = "no-referrer"
                output["X-Frame-Options"] = "DENY"
                output["Content-Security-Policy"] = (
                    "default-src 'none'; script-src 'self'; style-src 'self'; font-src 'self'; "
                    "img-src 'self' https://cards.scryfall.io; connect-src 'self'; base-uri 'none'; frame-ancestors 'none'; form-action 'self'"
                )
                if scope["scheme"] == "https":
                    output["Strict-Transport-Security"] = (
                        "max-age=31536000"  # Apply only to this HTTPS hostname.
                    )
                if path.startswith(("/api/", "/mtg-admin")) or output.get("content-type", "").startswith(
                    "text/html"
                ):
                    output["Cache-Control"] = (
                        "private, no-store"  # Avoid shared receipts, tokens or stale app shells.
                    )
            await send(message)  # Send the protected response to the client.

        async def reject(status, detail):
            await JSONResponse({"detail": detail}, status_code=status)(
                scope, receive, secure_send
            )  # Use the regular security headers.

        host = headers.get("host", "").lower()  # Read the Host preserved by the internal proxy.
        if origin and host != urlsplit(origin).netloc:
            return await reject(400, "Unknown workshop hostname.")
        if scope["method"] != "POST":
            return await self.app(scope, receive, secure_send)  # Read-only routes need no JSON body.

        expected = origin or (
            scope["scheme"] + "://" + host
        )  # Fresh installations can use the actual origin.
        sent_origin = headers.get("origin")
        if (sent_origin is not None and sent_origin.lower() != expected) or headers.get(
            "sec-fetch-site"
        ) in {"cross-site", "same-site"}:
            return await reject(403, "Open the workshop on its own site to submit this form.")
        if headers.get("content-type", "").partition(";")[0].lower() != "application/json":
            return await reject(415, "Send application/json.")
        body = bytearray()  # Bound memory even when a proxy streams a request without Content-Length.
        while True:
            message = await receive()  # Read the next chunk before handing data to the JSON parser.
            if message["type"] == "http.disconnect":
                return
            chunk = message.get("body", b"")
            if len(body) + len(chunk) > MAX_BODY:
                return await reject(413, "Request exceeds the workshop's 256 KiB limit.")
            body.extend(chunk)  # Buffer only bounded requests.
            if not message.get("more_body"):
                break

        async def replay():
            nonlocal body  # Deliver the validated bytes exactly once.
            if body is None:
                return await receive()  # Subsequent reads can still observe a disconnect.
            data, body = bytes(body), None
            return {"type": "http.request", "body": data, "more_body": False}

        await self.app(scope, replay, secure_send)  # Continue to FastAPI validation and authorization.
