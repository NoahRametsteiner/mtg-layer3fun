"""MTG Layer3Fun — same-origin website, passwordless sessions and orders."""

import hashlib  # Hash random session tokens before storing them.
import hmac  # Compare and authenticate short-lived email codes.
import json  # Persist a complete printing snapshot for every order.
import os  # Read cookie settings and the store's notification address.
import secrets  # Generate unpredictable codes, order IDs and sessions.
import smtplib  # Detect SMTP rejections.
import time  # Enforce expiration and per-hour limits.
from collections import Counter  # Count cards separately for each finish.
from contextlib import asynccontextmanager  # Attach startup and shutdown work to FastAPI.
from threading import Event, Thread  # Run durable mail delivery outside checkout.
from typing import Literal  # Restrict finish names to the three physical options.
from uuid import UUID  # Validate printing IDs and idempotency keys.

from fastapi import (
    Cookie,
    Depends,
    FastAPI,
    HTTPException,
    Request,
    Response,
)  # Define HTTP routes and authenticate requests.
from fastapi.responses import FileResponse, JSONResponse  # Return readable errors from request guards.
from fastapi.staticfiles import StaticFiles  # Serve the compiled Svelte app from this same process.
from pydantic import BaseModel, EmailStr, Field  # Validate and bound client data.
from fastapi.exceptions import (
    RequestValidationError,
)  # Hide submitted authentication data on validation failures.
from fastapi.exception_handlers import (
    request_validation_exception_handler,
)  # Keep ordinary field validation messages.
from .admin import router as admin_router  # Mount the owner-only order API.
from .security import (
    BrowserSecurity,
    public_origin,
    rate_limit,
)  # Enforce origin, body and client limits.
from . import mail  # Share SMTP delivery between sign-in and order notifications.
from .catalog import router  # Include search and deck import.
from .pricing import configured_prices, price_sheets  # Quote and save prices using integer euro cents.
from .storage import ROOT, database, initialize, unpack_receipt  # Use one persistent SQLite database.

code_key = secrets.token_bytes(
    32
)  # Restarting the single worker invalidates pending codes while preserving sessions.
cookie_name = "layer3fun_session"  # Keep a dedicated cookie for the shop.
session_lifetime = 30 * 86400  # Sign back in after thirty days.


@asynccontextmanager
async def lifespan(app):
    app.state.origin = public_origin()  # Validate deployment trust settings before serving traffic.
    app.state.prices = configured_prices()  # Validate the price settings before accepting orders.
    initialize()  # Create tables and register the featured printings before accepting requests.
    stop = Event()  # Signal a clean shutdown to the delivery worker.
    worker = Thread(target=mail.deliver_orders, args=(stop,), daemon=True)  # One worker owns the outbox.
    worker.start()  # Retry undelivered notifications from earlier runs.
    try:
        yield  # Serve requests until shutdown.
    finally:
        stop.set()  # Leave remaining work on disk.
        mail.wake.set()  # Interrupt the background wait.
        worker.join(timeout=15)  # Let in-flight SMTP finish within its timeout.


app = FastAPI(
    title="MTG Layer3Fun", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None
)  # Expose the shop.
app.include_router(router)  # Register exact-print catalog and decklist endpoints.


app.include_router(admin_router)  # Authentication is enforced by each administrative route.
app.add_middleware(BrowserSecurity)  # Protect public and private routes, including their error responses.


@app.exception_handler(RequestValidationError)
async def validation_error(request: Request, exc: RequestValidationError):
    if request.url.path in {"/api/admin/login", "/api/auth/verify"}:
        return JSONResponse(
            {"detail": "Check the sign-in details and try again."}, status_code=422
        )  # Do not reflect tokens or codes.
    return await request_validation_exception_handler(
        request, exc
    )  # Preserve useful validation messages elsewhere.


class Address(BaseModel):
    email: EmailStr  # Reject malformed email addresses before using SMTP.


class Verification(Address):
    code: str = Field(pattern=r"^[0-9]{6}$")  # Accept exactly six ASCII digits, including leading zeros.


def code_digest(email, code):
    return hmac.digest(
        code_key, f"{email}|{code}".encode(), "sha256"
    ).hex()  # Bind the code to its address.


@app.post("/api/auth/code", status_code=202)
def request_code(body: Address, request: Request):
    email = str(body.email).casefold()  # Use the same account for capitalization variants.
    now = int(time.time())  # Use one timestamp for the transaction.
    ip = (
        request.client.host if request.client else "unknown"
    )  # Trust only addresses supplied by the ASGI server.
    code = f"{secrets.randbelow(1_000_000):06d}"  # Generate a new six-digit code with secure randomness.
    digest = code_digest(email, code)  # Store only the keyed digest.
    with database() as db:
        db.execute("BEGIN IMMEDIATE")  # Serialize concurrent send requests before checking limits.
        db.execute("DELETE FROM sends WHERE created<=?", (now - 3600,))  # Retain only the rolling hour.
        db.execute("DELETE FROM codes WHERE expires<=?", (now,))  # Drop expired codes.
        db.execute("DELETE FROM sessions WHERE expires<=?", (now,))  # Remove expired sessions.
        count, last = db.execute(
            "SELECT count(*), max(created) FROM sends WHERE email=?", (email,)
        ).fetchone()  # Track this inbox.
        ip_count = db.execute("SELECT count(*) FROM sends WHERE ip=?", (ip,)).fetchone()[
            0
        ]  # Limit bursts across addresses.
        if count >= 5 or ip_count >= 30 or (last and now - last < 60):
            raise HTTPException(
                429,
                "Please wait before requesting another code. Each email can receive five codes per hour.",
            )
        db.execute(
            "INSERT INTO sends VALUES (?, ?, ?)", (email, ip, now)
        )  # Count even unsuccessful deliveries.
        db.execute(
            "INSERT OR REPLACE INTO codes VALUES (?, ?, ?, 5)", (email, digest, now + 600)
        )  # Replace older codes.
    try:
        mail.send_code(email, code)  # Deliver the one-time code in both HTML and plain text.
    except (OSError, ValueError, KeyError, smtplib.SMTPException) as exc:
        with database() as db:
            db.execute(
                "DELETE FROM codes WHERE email=? AND digest=?", (email, digest)
            )  # Invalidate only this failed delivery.
        raise HTTPException(
            503, "The login email could not be sent. Contact the workshop owner."
        ) from exc
    return {"sent": True}  # Never expose the code to the browser.


@app.post("/api/auth/verify")
def verify(body: Verification, response: Response, request: Request):
    rate_limit(request, "otp-verify", 40, 600)  # Bound guesses across inboxes as well as per code.
    email = str(body.email).casefold()  # Match the same normalized address used during issuance.
    now = int(time.time())  # Check expiry inside the atomic verification operation.
    with database() as db:
        db.execute("BEGIN IMMEDIATE")  # Only one request can consume a code.
        row = db.execute(
            "SELECT * FROM codes WHERE email=?", (email,)
        ).fetchone()  # Look up the current challenge.
        valid = bool(
            row
            and row["expires"] > now
            and row["attempts"] > 0
            and hmac.compare_digest(row["digest"], code_digest(email, body.code))
        )
        if valid:
            db.execute("DELETE FROM codes WHERE email=?", (email,))  # Make this code single-use.
            db.execute("INSERT OR IGNORE INTO verified_users(email) VALUES(?)", (email,))  # Count repeat sign-ins only once.
            token = secrets.token_urlsafe(32)  # Give the browser an opaque 256-bit session token.
            db.execute(
                "INSERT INTO sessions VALUES (?, ?, ?)",
                (hashlib.sha256(token.encode()).hexdigest(), email, now + session_lifetime),
            )  # Store only its hash.
        elif row:
            db.execute(
                "UPDATE codes SET attempts=max(0,attempts-1) WHERE email=?", (email,)
            )  # Persist every failed attempt.
    if not valid:  # Raise after the transaction commits the attempt counter.
        raise HTTPException(400, "Invalid or expired code. Check it or request a new one.")
    response.set_cookie(
        cookie_name,
        token,
        httponly=True,
        secure=os.getenv("COOKIE_SECURE", "true").lower() == "true",
        samesite="lax",
        max_age=session_lifetime,
        path="/",
    )  # Keep JavaScript away from the session token.
    return {"email": email}  # Confirm the signed-in identity.


def current_user(token: str | None = Cookie(None, alias=cookie_name)):
    if token:  # Anonymous requests can still browse the catalog.
        with database() as db:
            row = db.execute(
                "SELECT email FROM sessions WHERE digest=? AND expires>?",
                (hashlib.sha256(token.encode()).hexdigest(), time.time()),
            ).fetchone()
            if row:
                return row["email"]  # Trust only the server-side identity.
    return None


def require_user(email=Depends(current_user)):
    if not email:  # Protect both reading and writing orders.
        raise HTTPException(401, "Sign in with your email to continue.")
    return email


@app.get("/api/prices")
def current_prices():
    return app.state.prices  # Guests and signed-in buyers see the same active per-sheet rates.


@app.get("/api/me")
def me(email=Depends(current_user)):
    return {"email": email}  # Restore an existing session when the app opens.


@app.post("/api/auth/logout")
def logout(response: Response, token: str | None = Cookie(None, alias=cookie_name)):
    if token:
        with database() as db:
            db.execute(
                "DELETE FROM sessions WHERE digest=?", (hashlib.sha256(token.encode()).hexdigest(),)
            )  # Revoke the session immediately.
    response.delete_cookie(cookie_name, path="/")  # Remove the browser copy as well.
    return {"signed_out": True}


class Line(BaseModel):
    id: UUID  # Accept an exact Scryfall printing.
    finish: Literal["Non Foil", "Foil", "Surge Foil"]  # Reject unsupported finishes.
    qty: int = Field(ge=1, le=999, strict=True)  # Bound each card/finish combination.


class Order(BaseModel):
    expected_total_cents: int | None = Field(
        default=None, ge=0, strict=True
    )  # Updated clients confirm the amount displayed.
    key: UUID  # Reusing this key safely retries an interrupted checkout.
    items: list[Line] = Field(min_length=1, max_length=300)  # Keep an order within a practical size.


@app.post("/api/orders")
def checkout(order: Order, email=Depends(require_user)):
    quantities = Counter()  # Merge duplicates before applying sheet rules.
    totals = Counter()  # Aggregate physical sheets independently of card name.
    for line in order.items:
        quantities[(str(line.id), line.finish)] += line.qty  # Combine the same printing and finish.
        totals[line.finish] += line.qty  # Different printings may share a sheet.
    if any(qty > 999 for qty in quantities.values()):
        raise HTTPException(422, "Use up to 999 copies of one printing per finish.")
    with database() as db:
        db.execute("BEGIN IMMEDIATE")  # Make duplicate detection and saving one operation.
        old = db.execute(
            "SELECT id FROM orders WHERE email=? AND request_key=?", (email, str(order.key))
        ).fetchone()
        if old:  # A lost response or double click must not create another order or email.
            return {"id": old["id"]}
        recent = db.execute(
            "SELECT count(*) FROM orders WHERE email=? AND created>?", (email, int(time.time()) - 3600)
        ).fetchone()[0]
        if recent >= 20:  # Bound owner email volume; retries above still return the existing receipt.
            raise HTTPException(429, "Too many new orders in the last hour. Please try again later.")
        items = []  # Build an immutable snapshot using only server-trusted card data.
        for (card_id, finish), qty in quantities.items():
            record = db.execute(
                "SELECT payload FROM cards WHERE id=?", (card_id,)
            ).fetchone()  # Resolve the exact printing.
            if not record:
                raise HTTPException(422, "Unknown printing. Search for it again before ordering.")
            items.append(
                {"card": json.loads(record["payload"]), "finish": finish, "qty": qty}
            )  # Keep the details for fulfillment.
        charges = price_sheets(totals, app.state.prices)  # Mix printings before rounding each finish up.
        total = sum(line["sheets"] * line["rate_cents"] for line in charges.values())  # Bill in cents.
        if order.expected_total_cents is not None and order.expected_total_cents != total:
            raise HTTPException(
                409, "Prices changed. Review the updated total before placing your order."
            )
        identifier = "L3-" + secrets.token_hex(6).upper()  # Generate a recognizable order reference.
        db.execute(
            "INSERT INTO orders(id,email,request_key,created,items,total_cents,sheet_charges) VALUES(?,?,?,?,?,?,?)",
            (identifier, email, str(order.key), int(time.time()), json.dumps(items), total, json.dumps(charges)),
        )  # Save before attempting SMTP.
    mail.wake.set()  # Deliver the pending notification after the order commits.
    return {"id": identifier}


@app.get("/api/orders")
def history(email=Depends(require_user)):
    with database() as db:
        rows = db.execute(
            "SELECT id,created,items,total_cents,sheet_charges,status FROM orders WHERE email=? ORDER BY created DESC,rowid DESC",
            (email,),
        )  # Scope every result to this session.
        return [unpack_receipt(row) for row in rows]  # Return newest orders first.


@app.get("/api/featured")
def featured():
    return json.loads(
        (ROOT / "backend/featured.json").read_text()
    )  # Serve the initial catalog without a remote call.


@app.get("/mtg-admin", include_in_schema=False)
@app.get("/mtg-admin/", include_in_schema=False)
def admin_page():
    return FileResponse(
        ROOT / "frontend/dist/index.html"
    )  # This shell contains no order or account data.


app.mount(
    "/", StaticFiles(directory=ROOT / "frontend/dist", html=True, check_dir=False), name="workshop"
)  # Serve production Svelte assets last.
