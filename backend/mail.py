"""SMTP delivery and the durable order-notification queue."""

import logging  # Report delivery failures without logging codes or secrets.
import os  # Read SMTP credentials only on the server.
import smtplib  # Send email with the Python standard library.
import ssl  # Verify the SMTP server's TLS certificate.
import time  # Schedule delivery retries.
from datetime import (
    datetime,
    timezone,
)  # Label email timestamps explicitly for buyers in different time zones.
from html import escape  # Keep receipt data safe in HTML text and link attributes.
from string import Template  # Fill the email layout without adding a templating dependency.
from email.message import EmailMessage  # Construct properly encoded plain-text messages.
from threading import Event  # Wake the worker after checkout or during shutdown.
from .pricing import euros, sheet_count  # Print saved amounts in EUR.
from .storage import ROOT, database, unpack_receipt  # Read and update durable notification state.

wake = Event()  # Signal that a new order may be ready for delivery.


def send(to, subject, body, message_id=None, *, html=None):
    message = EmailMessage()  # Let the standard library handle headers and encoding.
    message["From"] = os.environ["MAIL_FROM"]  # Use the sender approved by the SMTP provider.
    message["To"] = to  # Deliver to the verified user or configured owner.
    message["Subject"] = subject  # Distinguish login codes from order details.
    if message_id:  # Give retries of an order notification the same Message-ID.
        message["Message-ID"] = message_id
    message.set_content(body)  # Use plain text for compatibility with all mail clients.
    if html:
        message.add_alternative(
            html, subtype="html"
        )  # Add a rich version alongside the accessible plain text.
    mode = os.getenv("SMTP_SECURITY", "starttls")  # Choose explicit TLS or TLS from connection start.
    if mode not in {"starttls", "ssl"}:  # Refuse accidental plaintext delivery.
        raise ValueError("SMTP_SECURITY must be starttls or ssl")
    host = os.environ["SMTP_HOST"]  # Require a real delivery service.
    port = int(
        os.getenv("SMTP_PORT", "465" if mode == "ssl" else "587")
    )  # Use the provider's submission port.
    tls = ssl.create_default_context()  # Check the server against system certificate authorities.
    connection = (
        smtplib.SMTP_SSL(host, port, timeout=12, context=tls)
        if mode == "ssl"
        else smtplib.SMTP(host, port, timeout=12)
    )
    with connection as smtp:  # Close the connection after the message is accepted.
        if mode == "starttls":  # Upgrade before sending credentials or message content.
            smtp.starttls(context=tls)
        if os.getenv("SMTP_USER"):  # Relays using IP authentication can omit a username.
            smtp.login(os.environ["SMTP_USER"], os.environ["SMTP_PASSWORD"])
        smtp.send_message(message)  # Raise if delivery fails so callers can handle it.


def send_code(email, code):
    template = (ROOT / "backend/otp.html").read_text(
        encoding="utf-8"
    )  # Keep email design separate from delivery.
    text = f"Your MTG Layer3Fun sign-in code is {code}. It expires in 10 minutes.\n\nIf you did not request it, you can ignore this email."
    send(
        email, "Your MTG Layer3Fun sign-in code", text, html=template.replace("{{code}}", code)
    )  # The only substitution is six server-generated digits.


# Load the owner and buyer receipt layout from the file next to otp.html.
ORDER_EMAIL_HTML = Template((ROOT / "backend/order.html").read_text(encoding="utf-8"))


def notify(order, *, customer=False):
    receipt = unpack_receipt(order)  # Read the frozen rates even after a price edit or SMTP retry.
    items = receipt["items"]
    charges = receipt["sheet_charges"]  # Historical per-card orders have no sheet charge snapshot.
    total_sheets = 0  # Add physical sheets for each finish separately.
    # Choose each destination independently so the customer's email has its own To header and link.
    recipient = order["email"] if customer else os.environ["ORDER_EMAIL"]
    heading = "Order confirmed" if customer else "New order"
    intro = (
        "We received your order. Your printings and prices are listed below."
        if customer
        else f"Ordered by {escape(order['email'])}."
    )
    lines = [
        f"{heading} · {order['id']}",
        f"Customer: {order['email']}",
        f"Order total: {euros(order['total_cents'])}",  # Use the saved receipt even if delivery is retried later.
        "",
    ]  # Identify the order and its owner.
    sections = []  # Build an HTML row group per stock using the same loop as plain text.
    for finish in ("Non Foil", "Foil", "Surge Foil"):  # Group the print job by physical stock.
        group = [item for item in items if item["finish"] == finish]  # Keep only this finish.
        if group:
            total = sum(item["qty"] for item in group)  # Count cards including repeated copies.
            card_label = "card" if total == 1 else "cards"  # Partial orders can contain a single card.
            sheets = charges[finish]["sheets"] if charges else sheet_count(total)
            total_sheets += sheets  # Partially filled sheets still need their own physical stock.
            detail = f"{sheets} {'sheet' if sheets == 1 else 'sheets'}"
            if charges:  # Sheet-priced orders show one subtotal per finish.
                rate = charges[finish]["rate_cents"]
                detail += f" × {euros(rate)} = {euros(sheets * rate)}"
            lines.append(f"{finish} — {total} {card_label} / {detail}")
            sections.append(
                f'<tbody><tr><th colspan="2" scope="rowgroup" align="left" '
                f'style="background:#303030;border-left:3px solid #f25623;padding:8px;color:#ffffff">'
                f'{finish} <span style="font-weight:normal;color:#dedede">· {total} {card_label} · '
                f"{detail}</span></th></tr>"
            )
            for item in group:  # Include unambiguous printing identifiers and source links.
                card = item["card"]
                name = escape(
                    card["name"]
                )  # Card names can contain punctuation and HTML-significant characters.
                if card["url"].startswith(("https://scryfall.com/", "https://www.scryfall.com/")):
                    name = f'<a href="{escape(card["url"])}" style="color:#ffad90">{name}</a>'  # Link only to the printing provider.
                quantity = item["qty"]  # Sheet-priced cards list only the number to print.
                amount = f"×{quantity}"
                lines.append(f"  {quantity} × {card['name']} ({card['set']}) {card['number']}")
                if not charges:  # Keep the original line totals on historical receipts.
                    unit = euros(item["unit_cents"])
                    subtotal = euros(quantity * item["unit_cents"])
                    amount = f"<strong>{subtotal}</strong><br><small>{quantity} × {unit}</small>"
                    lines.append(f"  {unit} each · {subtotal} for this line")
                lines.append(f"  {card['url']}")
                sections.append(
                    f'<tr><td style="padding:9px 5px;border-bottom:1px solid #4d4d4d"><strong>{name}</strong><br>'
                    f"<small>{escape(card['set'])} · #{escape(str(card['number']))}</small></td>"
                    f'<td align="right" style="padding:9px 5px;border-bottom:1px solid #4d4d4d">'
                    f"{amount}</td></tr>"
                )
            sections.append("</tbody>")  # Finish this stock group before the next one.
            lines.append("")  # Separate finishes in the plain-text email.
    count = sum(item["qty"] for item in items)  # Count physical copies across all stocks.
    origin = (
        os.getenv("PUBLIC_ORIGIN", "").strip().rstrip("/")
    )  # The app validates this HTTPS origin at startup.
    action = ""  # The receipt also works when the shop has no configured public URL.
    if origin.startswith("https://"):
        url = origin + (
            "/#orders" if customer else "/mtg-admin"
        )  # Link to the appropriate authenticated view.
        label = "View my orders" if customer else "Open order administration"
        action = (
            f'<tr><td style="padding:16px 28px;border-top:1px solid #4d4d4d"><a href="{escape(url)}" '
            f'style="color:#ffad90;font-size:14px;font-weight:bold">{label}</a></td></tr>'
        )
        lines.append(f"{label}: {url}")  # Keep the plain-text alternative equally useful.
    html = ORDER_EMAIL_HTML.substitute(
        heading=heading,
        intro=intro,
        reference=escape(order["id"]),
        total=euros(order["total_cents"]),
        count=count,
        card_label="card" if count == 1 else "cards",
        sheet_count=f"{total_sheets} {'sheet' if total_sheets == 1 else 'sheets'}",
        column_label="Copies" if charges else "Line total",
        printings="".join(sections),
        action=action,
    )  # Fill the inline-styled receipt from the frozen snapshot.
    subject = (
        f"Your MTG Layer3Fun order {order['id']}" if customer else f"MTG Layer3Fun order {order['id']}"
    )
    suffix = "-buyer" if customer else ""  # Retry with the same Message-ID for this specific recipient.
    send(
        recipient, subject, "\n".join(lines), f"<{order['id']}{suffix}@mtg-layer3fun.invalid>", html=html
    )


STATUS_EMAIL_HTML = Template((ROOT / "backend/status_update.html").read_text(encoding="utf-8"))


def send_status_update(event):
    reference = event["order_id"]  # Use the same reference the buyer sees in My orders.
    before, after = (
        event["previous"],
        event["status"],
    )  # Render this transition, even if another change is already queued.
    total = euros(event["total_cents"])  # Use the original order amount stored at checkout.
    ordered = datetime.fromtimestamp(event["created"], timezone.utc).strftime("%d %b %Y, %H:%M UTC")
    updated = datetime.fromtimestamp(event["changed_at"], timezone.utc).strftime("%d %b %Y, %H:%M UTC")
    text = [
        f"Order {reference}",
        f"Status: {before} → {after}",
        f"Order total: {total}",
        f"Ordered: {ordered}",
        f"Updated: {updated}",
    ]  # Use only summary fields in both alternatives.
    origin = (
        os.getenv("PUBLIC_ORIGIN", "").strip().rstrip("/")
    )  # PUBLIC_ORIGIN is validated at application startup.
    action = ""
    if origin.startswith("https://"):
        url = origin + "/#orders"  # The buyer signs in to open their own receipt.
        text.append(f"View my orders: {url}")
        action = (
            f'<tr><td style="padding:16px 28px;border-top:1px solid #4d4d4d">'
            f'<a href="{escape(url)}" style="color:#ffad90;font-weight:bold">View my orders</a></td></tr>'
        )
    html = STATUS_EMAIL_HTML.substitute(
        reference=escape(reference),
        previous=escape(before),
        status=escape(after),
        total=total,
        ordered=ordered,
        updated=updated,
        action=action,
    )
    send(
        event["email"],
        f"MTG Layer3Fun · {reference} · {after}",
        "\n".join(text),
        f"<{reference}-status-{event['id']}@mtg-layer3fun.invalid>",
        html=html,
    )  # Retries reuse this message identifier.


def deliver_status_updates(stop):
    with database() as db:
        pending = (
            db.execute(
                """SELECT s.id, s.order_id, s.previous, s.status, s.changed_at, o.created, o.email, o.total_cents
               FROM status_mail AS s JOIN orders AS o ON o.id=s.order_id
               WHERE s.retry_after<=? AND o.buyer_notified=1
                 AND NOT EXISTS (SELECT 1 FROM status_mail AS earlier WHERE earlier.order_id=s.order_id AND earlier.id<s.id)
               ORDER BY s.id LIMIT 20""",
                (int(time.time()),),
            ).fetchall()
        )  # Send after the initial receipt and in order for each buyer's order. No deck data is selected.
    for event in pending:
        if stop.is_set():
            break  # Leave unsent changes on disk through shutdown.
        try:
            send_status_update(event)  # Release all database locks before connecting to SMTP.
        except (OSError, ValueError, KeyError, smtplib.SMTPException) as exc:
            logging.warning("Order %s status mail pending (%s)", event["order_id"], type(exc).__name__)
            with database() as db:
                db.execute(
                    "UPDATE status_mail SET retry_after=? WHERE id=?",
                    (int(time.time()) + 60, event["id"]),
                )
        else:
            with database() as db:
                db.execute(
                    "DELETE FROM status_mail WHERE id=?", (event["id"],)
                )  # Acknowledge acceptance before advancing this order.
    return bool(pending)  # Check immediately for subsequent transitions that became eligible.


def prepare_buyer_queue():
    with database() as db:
        db.execute("BEGIN IMMEDIATE")  # Apply the upgrade and backfill as one transaction.
        columns = {row["name"] for row in db.execute("PRAGMA table_info(orders)")}
        if "buyer_notified" not in columns:
            db.execute("ALTER TABLE orders ADD COLUMN buyer_notified INTEGER NOT NULL DEFAULT 0")
            db.execute("ALTER TABLE orders ADD COLUMN buyer_retry_after INTEGER NOT NULL DEFAULT 0")
            db.execute(
                "UPDATE orders SET buyer_notified=1 WHERE notified=1"
            )  # Skip receipts already processed before installation.


def deliver_orders(stop):
    prepare_buyer_queue()  # Checkout already defaults new orders into both delivery queues.
    queues = (
        ("owner", "notified", "retry_after"),
        ("buyer", "buyer_notified", "buyer_retry_after"),
    )  # These internal constants are the only identifiers interpolated into the SQL below.
    while not stop.is_set():
        wake.clear()  # A checkout after this point wakes the next polling interval.
        backlog = False
        for role, done, retry in queues:
            with database() as db:
                pending = db.execute(
                    f"SELECT * FROM orders WHERE {done}=0 AND {retry}<=? ORDER BY created LIMIT 20",
                    (int(time.time()),),
                ).fetchall()  # Release SQLite before opening an SMTP connection.
            backlog = backlog or len(pending) == 20
            for order in pending:
                if stop.is_set():
                    return
                try:
                    notify(order, customer=role == "buyer")  # Each role receives a separate SMTP message.
                except (OSError, ValueError, KeyError, smtplib.SMTPException) as exc:
                    logging.warning(
                        "Order %s %s mail pending (%s)", order["id"], role, type(exc).__name__
                    )
                    with database() as db:
                        db.execute(
                            f"UPDATE orders SET {retry}=? WHERE id=?",
                            (int(time.time()) + 60, order["id"]),
                        )
                else:
                    with database() as db:
                        db.execute(
                            f"UPDATE orders SET {done}=1 WHERE id=?", (order["id"],)
                        )  # Retry only unfinished deliveries.
        had_updates = deliver_status_updates(
            stop
        )  # Check status changes even while new receipts are queued.
        if not backlog and not had_updates:
            wake.wait(30)  # Retry due mail or wake immediately when checkout creates another order.
