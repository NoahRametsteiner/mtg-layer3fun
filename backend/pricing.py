"""EUR pricing for current quotes and immutable order receipts."""

import os  # Docker Compose supplies the owner's .env settings to the process.

# These are also the agreed prices for orders placed before prices were recorded.
ORIGINAL_CENTS = {"Non Foil": 40, "Foil": 50, "Surge Foil": 50}


def configured_prices():
    prices = {}  # Load the active price per card once at startup.
    for finish, default in ORIGINAL_CENTS.items():
        key = "PRICE_" + finish.upper().replace(" ", "_") + "_CENTS"  # For example, PRICE_NON_FOIL_CENTS.
        raw = os.getenv(key, str(default)).strip()  # Existing installations can omit the new settings.
        if (
            not raw.isascii() or not raw.isdecimal() or len(raw) > 9
        ):  # Keep even the largest cart exact in JavaScript.
            raise ValueError(f"{key} must contain 1–9 digits in whole euro cents.")
        prices[finish] = int(raw)  # Integer cents avoid floating-point rounding.
    return prices


def snapshot_cost(items, prices):
    total = 0  # Accumulate the order in whole euro cents.
    for item in items:
        item["unit_cents"] = prices[item["finish"]]  # Freeze the price beside the ordered quantity.
        total += item["qty"] * item["unit_cents"]  # Count every copy at its saved unit price.
    return total  # Persist this total in the same transaction as the line items.


def euros(cents):
    return f"€{cents // 100}.{cents % 100:02d}"  # Format an exact EUR amount for plain-text email.
