"""SMTP delivery and the durable order-notification queue."""

import json  # Read the immutable order snapshot.
import logging  # Report delivery failures without logging codes or secrets.
import os  # Read SMTP credentials only on the server.
import smtplib  # Send email with the Python standard library.
import ssl  # Verify the SMTP server's TLS certificate.
import time  # Schedule delivery retries.
from email.message import EmailMessage  # Construct properly encoded plain-text messages.
from threading import Event  # Wake the worker after checkout or during shutdown.
from .pricing import euros  # Print saved amounts in EUR.
from .storage import ROOT, database  # Read and update durable notification state.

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


def notify(order):
    items = json.loads(order["items"])  # Use exactly the printings saved at checkout.
    lines = [
        f"Order {order['id']}",
        f"Customer: {order['email']}",
        f"Order total: {euros(order['total_cents'])}",  # Use the saved receipt even if delivery is retried later.
        "",
    ]  # Identify the order and its owner.
    for finish in ("Non Foil", "Foil", "Surge Foil"):  # Group the print job by physical stock.
        group = [item for item in items if item["finish"] == finish]  # Keep only this finish.
        if group:
            total = sum(item["qty"] for item in group)  # Count cards including repeated copies.
            lines.append(
                f"{finish} — {total} cards / {total // 9} sheet(s)"
            )  # Show how many sheets to prepare.
            for item in group:  # Include unambiguous printing identifiers and source links.
                card = item["card"]
                lines.extend(
                    [
                        f"  {item['qty']} × {card['name']} ({card['set']}) {card['number']}",
                        f"  {euros(item['unit_cents'])} each · {euros(item['qty'] * item['unit_cents'])} for this line",
                        f"  {card['url']}",
                    ]
                )
            lines.append("")  # Separate finishes in the email.
    send(
        os.environ["ORDER_EMAIL"],
        f"MTG Layer3Fun order {order['id']}",
        "\n".join(lines),
        f"<{order['id']}@mtg-layer3fun.invalid>",
    )  # Stable ID makes occasional duplicate email recognizable.


def deliver_orders(stop):
    while not stop.is_set():  # A single worker runs for the lifetime of the FastAPI process.
        wake.clear()  # Reset before reading to avoid losing a concurrent checkout notification.
        with database() as db:  # Release the connection before performing any network I/O.
            pending = db.execute(
                "SELECT * FROM orders WHERE notified=0 AND retry_after<=? ORDER BY created LIMIT 20",
                (int(time.time()),),
            ).fetchall()  # Process the oldest pending orders first.
        for order in pending:
            if stop.is_set():  # Leave unfinished orders in SQLite for the next startup.
                return
            try:
                notify(order)  # SMTP acceptance is the point at which an email is marked sent.
            except (OSError, ValueError, KeyError, smtplib.SMTPException) as exc:
                logging.warning(
                    "Order %s mail pending (%s), retrying in 60 seconds", order["id"], type(exc).__name__
                )
                with database() as db:
                    db.execute(
                        "UPDATE orders SET retry_after=? WHERE id=?", (int(time.time()) + 60, order["id"])
                    )  # Back off this order.
            else:
                with database() as db:
                    db.execute(
                        "UPDATE orders SET notified=1 WHERE id=?", (order["id"],)
                    )  # Remove accepted email from the queue.
        if len(pending) < 20:  # Immediately drain a backlog, otherwise sleep until checkout or retry.
            wake.wait(30)
