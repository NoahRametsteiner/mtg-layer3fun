"""EUR pricing for nine-card sheets and historical per-card receipts."""

import os  # Docker Compose loads prices from the owner's private .env.

CARDS_PER_SHEET = 9  # A sheet holds one finish and can contain different printings.
DEFAULT_SHEET_CENTS = {"Non Foil": 360, "Foil": 450, "Surge Foil": 450}
ORIGINAL_CENTS = {"Non Foil": 40, "Foil": 50, "Surge Foil": 50}  # Only for unpriced historical orders.


def configured_prices():
    prices = {}  # Load one rate per finish at startup.
    for finish, default in DEFAULT_SHEET_CENTS.items():
        key = "SHEET_PRICE_" + finish.upper().replace(" ", "_") + "_CENTS"
        raw = os.getenv(key, str(default)).strip()  # Allow a fresh installation to use the standard rates.
        if not raw.isascii() or not raw.isdecimal() or len(raw) > 9:
            raise ValueError(f"{key} must contain 1–9 digits in whole euro cents.")
        prices[finish] = int(raw)  # Keep the quote exact in Python and JavaScript.
    return prices


def sheet_count(cards):
    return (cards + CARDS_PER_SHEET - 1) // CARDS_PER_SHEET  # Charge for each started sheet.


def price_sheets(counts, prices):
    return {
        finish: {"sheets": sheet_count(counts[finish]), "rate_cents": rate}
        for finish, rate in prices.items() if counts.get(finish)  # Omit unused finishes from the receipt.
    }


def legacy_card_total(items):
    for item in items:  # Preserve the unit prices promised before receipts recorded prices.
        item["unit_cents"] = ORIGINAL_CENTS[item["finish"]]
    return sum(item["qty"] * item["unit_cents"] for item in items)


def euros(cents):
    return f"€{cents // 100}.{cents % 100:02d}"  # Format an exact EUR amount for plain-text email.
