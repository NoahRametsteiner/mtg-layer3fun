"""Token-based administrator sessions and order status management."""

import hmac  # Compare secrets in constant time and bind sessions to the configured token.
import json  # Read the saved production quantities for open print jobs.
import os  # Read the secret only on the server.
import secrets  # Create independent, opaque browser session identifiers.
import time  # Enforce an absolute session lifetime.
from collections import Counter  # Combine legacy printings of one finish within a single order.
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
from .pricing import DEFAULT_SHEET_CENTS, sheet_count  # Use the same finishes and sheet capacity as checkout.
from .security import rate_limit  # Limit token guesses by the verified client address.
from .storage import database, unpack_receipt  # Store revoked/active sessions and durable order statuses.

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


def workshop_overview(db):
    status_counts = dict.fromkeys(get_args(Status), 0)  # Keep empty queues visible.
    for row in db.execute("SELECT status, COUNT(*) AS quantity FROM orders GROUP BY status"):
        status_counts[row["status"]] = row["quantity"]  # Count across every page of orders.

    totals = db.execute("""
        SELECT COUNT(DISTINCT email) AS buyers,
               COALESCE(SUM(CASE WHEN status != 'Cancelled' THEN total_cents ELSE 0 END), 0) AS value_cents
        FROM orders
    """).fetchone()  # Use frozen totals because current sheet prices may have changed.
    verified = db.execute("SELECT COUNT(*) FROM verified_users").fetchone()[0]  # Includes users who never ordered.
    sheets = dict.fromkeys(DEFAULT_SHEET_CENTS, 0)  # Count only stock still in the print queue.
    for row in db.execute("""
        SELECT sheet_charges, CASE WHEN sheet_charges IS NULL THEN items END AS legacy_items
        FROM orders WHERE status IN ('Received', 'Printing')
    """):
        if row["sheet_charges"] is not None:
            for finish, charge in json.loads(row["sheet_charges"]).items():
                sheets[finish] += charge["sheets"]  # Use the exact sheet count saved for this order.
        else:
            copies = Counter()  # Older receipts stored card quantities without sheet counts.
            for item in json.loads(row["legacy_items"]):
                copies[item["finish"]] += item["qty"]  # Printings can share a sheet within the same order.
            for finish, quantity in copies.items():
                sheets[finish] += sheet_count(quantity)

    return {
        "verified_users": verified, "buyers": totals["buyers"], "orders": sum(status_counts.values()),
        "order_value_cents": totals["value_cents"], "by_status": status_counts, "sheets_to_print": sheets,
    }


@router.get("/orders", dependencies=[Depends(require_admin)])
def orders(page: int = Query(1, ge=1, le=10_000_000)):
    size = 25  # Browse all orders without loading every receipt on each visit.
    with database() as db:
        db.execute("BEGIN")  # Read the visible orders and workshop totals from the same SQLite snapshot.
        overview = workshop_overview(db)
        rows = db.execute(
            """SELECT id,email,created,items,total_cents,sheet_charges,status FROM orders
                            ORDER BY created DESC,rowid DESC LIMIT ? OFFSET ?""",
            (size + 1, (page - 1) * size),
        ).fetchall()
    return {
        "overview": overview,  # Only an authenticated administrator receives these aggregates.
        "orders": [unpack_receipt(row) for row in rows[:size]],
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
