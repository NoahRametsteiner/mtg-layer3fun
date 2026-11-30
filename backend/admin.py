"""Token-based administrator sessions and order status management."""

import hmac  # Compare secrets in constant time and bind sessions to the configured token.
import json  # Return saved order lines to the print operator.
import os  # Read the secret only on the server.
import secrets  # Create independent, opaque browser session identifiers.
import time  # Enforce an absolute session lifetime.
from typing import Literal, get_args  # Use one definition for validation and the UI options.
from fastapi import (
    APIRouter,
    Depends,
    HTTPException,
    Query,
    Request,
    Response,
)  # Protect every order-management route.
from pydantic import BaseModel, SecretStr  # Redact the token in the model's string representation.
from . import mail  # Wake the existing delivery worker after a status change commits.
from .security import rate_limit  # Limit token guesses by the verified client address.
from .storage import database  # Store revoked/active sessions and durable order statuses.

router = APIRouter(prefix="/api/admin")  # Keep owner-only operations together.
Status = Literal["Received", "Printing", "Ready", "Completed", "Cancelled"]  # Supported workflow states.
COOKIE = "__Host-layer3fun_admin"  # Browsers require Secure, Path=/ and no Domain for this cookie.
LIFETIME = 3600  # Require the admin token again after one hour.


def admin_key():
    key = os.getenv("ADMIN_TOKEN", "").encode()  # Never put the configured secret in a public response.
    if len(key) < 32:
        raise HTTPException(503, "Administrator access is not configured.")
    return key


def session_digest(key, token):
    return hmac.digest(
        key, token.encode(), "sha256"
    ).hex()  # Rotating ADMIN_TOKEN invalidates earlier sessions.


def require_admin(request: Request):
    token = request.cookies.get(
        COOKIE, ""
    )  # Customer cookies cannot authorize an administrative operation.
    if len(token) == 43:
        digest = session_digest(admin_key(), token)  # Only a keyed digest is kept in SQLite.
        with database() as db:
            if db.execute(
                "SELECT 1 FROM admin_sessions WHERE digest=? AND expires>?", (digest, time.time())
            ).fetchone():
                return digest
    raise HTTPException(401, "Sign in to the admin page.")


class Login(BaseModel):
    token: SecretStr  # Receive the master secret in a TLS-protected JSON body.


@router.post("/login")
def login(body: Login, request: Request, response: Response):
    if request.url.scheme != "https":
        raise HTTPException(403, "Admin sign-in requires HTTPS through the trusted proxy.")
    key = admin_key()  # Fail closed if the owner has not configured a token.
    rate_limit(request, "admin-login", 8, 900)  # Throttle guesses independently of customer sign-ins.
    if not hmac.compare_digest(body.token.get_secret_value().encode(), key):
        raise HTTPException(401, "Invalid administrator token.")
    token = secrets.token_urlsafe(32)  # Exchange the long-lived secret for a short-lived session.
    now = int(time.time())
    with database() as db:
        db.execute(
            "DELETE FROM admin_sessions WHERE expires<=?", (now,)
        )  # Drop obsolete session digests.
        db.execute(
            "INSERT INTO admin_sessions VALUES (?,?)", (session_digest(key, token), now + LIFETIME)
        )
    response.set_cookie(
        COOKIE, token, max_age=LIFETIME, secure=True, httponly=True, samesite="strict", path="/"
    )
    return {"signed_in": True}  # Never echo the configured token or session identifier.


@router.post("/logout")
def logout(response: Response, digest=Depends(require_admin)):
    with database() as db:
        db.execute(
            "DELETE FROM admin_sessions WHERE digest=?", (digest,)
        )  # Revoke server-side access immediately.
    response.delete_cookie(COOKIE, secure=True, httponly=True, samesite="strict", path="/")
    return {"signed_out": True}


@router.get("/orders", dependencies=[Depends(require_admin)])
def orders(page: int = Query(1, ge=1, le=10_000_000)):
    size = 25  # Browse all orders without loading every receipt on each visit.
    with database() as db:
        rows = db.execute(
            """SELECT id,email,created,items,total_cents,status FROM orders
                            ORDER BY created DESC,rowid DESC LIMIT ? OFFSET ?""",
            (size + 1, (page - 1) * size),
        ).fetchall()
    return {
        "orders": [{**dict(row), "items": json.loads(row["items"])} for row in rows[:size]],
        "more": len(rows) > size,
        "statuses": get_args(Status),
    }  # Drive the selector from the validated values.


class ChangeStatus(BaseModel):
    previous: Status  # Avoid overwriting a change made in another tab.
    status: Status  # Accept only a supported state.


@router.post("/orders/{order_id}/status", dependencies=[Depends(require_admin)])
def change_status(order_id: str, change: ChangeStatus):
    with database() as db:
        db.execute("BEGIN IMMEDIATE")  # Compare and update the status in one transaction.
        row = db.execute("SELECT status FROM orders WHERE id=?", (order_id,)).fetchone()
        if not row:
            raise HTTPException(404, "Order not found.")
        if row["status"] == change.status:
            return {"status": change.status}  # A repeated save or retry creates no new notification.
        if row["status"] != change.previous:
            raise HTTPException(409, "This order changed elsewhere. Refresh the orders and try again.")
        db.execute(
            "UPDATE orders SET status=? WHERE id=?", (change.status, order_id)
        )  # Preserve the immutable pricing snapshot.
        db.execute(
            "INSERT INTO status_mail(order_id, previous, status, changed_at) VALUES(?,?,?,?)",
            (order_id, row["status"], change.status, int(time.time())),
        )  # The outgoing update and status change either both commit or both roll back.
    mail.wake.set()  # Notify the worker only after the update is visible in SQLite.
    return {"status": change.status}  # Confirm the stored value before updating the UI.
