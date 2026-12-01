"""Scryfall search, Moxfield export parsing and optional public deck URL import."""

import json  # Encode bulk lookups and read remote card data.
import os  # Read the optional Moxfield-approved user agent.
import re  # Parse deck rows and validate public deck links.
import time  # Space outgoing API requests and respect backoff.
from functools import lru_cache  # Reuse repeated card searches.
from threading import Lock  # Share Scryfall's request budget across request threads.
from urllib.error import HTTPError, URLError  # Translate upstream errors into actionable messages.
from urllib.parse import urlencode  # Escape card names and search expressions.
from urllib.request import Request, urlopen  # Fetch JSON without an extra HTTP dependency.

from fastapi import (
    APIRouter,
    HTTPException,
    Query,
    Request as BrowserRequest,
)  # Declare the public catalog routes.
from pydantic import BaseModel, Field  # Bound incoming decklists before parsing.
from .security import rate_limit  # Protect shared upstream capacity on a public hostname.
from .storage import database, save_cards  # Save only catalog data supplied by Scryfall.

router = APIRouter(prefix="/api")  # Keep all browser-facing endpoints under the same origin.
gate = (
    Lock()
)  # ponytail: one FastAPI worker shares this limit; coordinate centrally before adding replicas.
next_call = 0.0  # Earliest monotonic time for the next Scryfall call.
blocked_until = 0.0  # A 429 pauses new calls without tying up request threads.


def fetch(url, *, body=None, agent="MTGLayer3Fun/1.0"):
    headers = {
        "User-Agent": agent,
        "Accept": "application/json",
        "Content-Type": "application/json",
    }  # Identify our application.
    payload = json.dumps(body).encode() if body is not None else None  # Supplying a body selects POST.
    with urlopen(
        Request(url, data=payload, headers=headers), timeout=12
    ) as response:  # Use verified HTTPS.
        return json.load(response)  # Decode the provider's JSON response.


def scryfall(path, body=None):
    global next_call, blocked_until  # Share timing across search and deck import.
    with gate:  # Make upstream calls sequential on the hobby server.
        if time.monotonic() < blocked_until:  # Respect the previous rate-limit response.
            raise HTTPException(429, "Scryfall is busy. Please try again shortly.")
        time.sleep(max(0.0, next_call - time.monotonic()))  # Stay below two calls per second.
        next_call = time.monotonic() + 0.55  # Reserve the next interval before sending.
        try:
            return fetch(
                "https://api.scryfall.com" + path, body=body
            )  # Only call the fixed API hostname.
        except HTTPError as exc:
            if exc.code == 404:  # An empty search is an ordinary result.
                raise HTTPException(404, "No cards match this search.") from exc
            if exc.code == 429:  # Block further calls for at least the provider's requested wait.
                retry = exc.headers.get("Retry-After", "60")  # Scryfall normally supplies seconds.
                blocked_until = time.monotonic() + max(60, int(retry) if retry.isdigit() else 60)
                raise HTTPException(429, "Scryfall is busy. Please try again shortly.") from exc
            raise HTTPException(502, "Scryfall could not complete this lookup. Try again.") from exc
        except (URLError, OSError, ValueError) as exc:  # Include timeouts and invalid upstream JSON.
            raise HTTPException(502, "Scryfall is unavailable. Try again shortly.") from exc


def printing(card):
    faces = card.get("card_faces", [])  # Double-faced cards can have separate images for each face.
    images = (
        [card["image_uris"]]
        if card.get("image_uris")
        else [f["image_uris"] for f in faces if f.get("image_uris")]
    )
    return {  # Keep the fields needed to display and fulfill an exact printing.
        "id": card["id"],
        "name": card["name"],
        "set": card["set"].upper(),  # Identify the card and expansion.
        "number": card["collector_number"],
        "lang": card["lang"],  # Preserve the selected printing's language for decklist exports.
        "set_name": card["set_name"],  # Identify its artwork variant.
        "art": images[0]["art_crop"] if images else "",  # Use a horizontal crop in the catalog.
        "faces": [image["normal"] for image in images],  # Show every available face in the picker.
        "artist": card.get("artist", ""),
        "url": card["scryfall_uri"],  # Credit and link back to the source.
    }


@lru_cache(maxsize=64)
def search_page(q, page, hour):
    params = urlencode(
        {"q": q, "unique": "prints", "order": "name", "page": page}
    )  # Keep alternate printings selectable.
    try:
        result = scryfall(
            "/cards/search?" + params
        )  # Fetch one page; the hour key expires cached searches.
    except HTTPException as exc:
        if exc.status_code == 404 and page == 1:  # Return a clear zero-result state for a new search.
            return {"cards": [], "more": False, "total": 0}
        raise  # Preserve network errors and invalid pagination.
    cards = [printing(card) for card in result["data"]]  # Normalize all returned printings.
    with database() as db:  # Cache authoritative metadata before clients can order.
        save_cards(db, cards)
    return {
        "cards": cards,
        "more": result["has_more"],
        "total": result["total_cards"],
    }  # Preserve pagination.


@router.get("/cards")
def search(
    request: BrowserRequest, q: str = Query(min_length=1, max_length=220), page: int = Query(1, ge=1)
):
    rate_limit(request, "search", 45, 60)  # Limit repeated queries from a single visitor.
    return search_page(
        q.strip(), page, int(time.time() // 3600)
    )  # Cache repeated queries for the current hour.


class Deck(BaseModel):
    text: str = Field(min_length=1, max_length=30000)  # Accept an exported text list or a public URL.


def identifiers(text):
    rows = []  # Preserve export order and quantities.
    sections = {
        "mainboard",
        "main deck",
        "deck",
        "commander",
        "commanders",
        "sideboard",
        "maybeboard",
        "companion",
        "companions",
        "considering",
    }  # Recognize headings.
    for number, raw in enumerate(text.splitlines(), 1):  # Keep source line numbers in error messages.
        line = raw.strip()  # Allow whitespace copied from the exporter.
        if (
            not line or line.startswith(("#", "//")) or line.strip("[]:").lower() in sections
        ):  # Skip headings and comments.
            continue
        line = re.sub(
            r"(?:\s+\*[^*]+\*|\s+#[^\n]*)+$", "", line
        ).strip()  # Drop export finish markers and tags.
        match = re.fullmatch(
            r"(\d+)[xX]?\s+(.+?)(?:\s+\(([\w]+)\)(?:\s+(\S+))?)?", line
        )  # Parse quantity, name, set, number.
        if not match or not 1 <= int(match[1]) <= 999:  # Reject malformed input before adding any cards.
            raise HTTPException(
                422, f"Check line {number}. Use a quantity from 1 to 999 followed by a card name."
            )
        key = {"name": match[2]}  # A plain name resolves to Scryfall's default printing.
        if match[3]:  # Preserve the requested set even when no number was included.
            key["set"] = match[3].lower()
        if match[4]:  # A set and collector number identify an exact printing.
            key = {"set": key["set"], "collector_number": match[4]}
        rows.append((int(match[1]), key))  # Retain repeated cards and their quantities.
    return rows  # The bulk resolver below handles both input formats.


def public_deck(url):
    match = re.fullmatch(
        r"https?://(?:www\.)?moxfield\.com/decks/([A-Za-z0-9_-]{8,60})/?(?:[?#]\S*)?", url
    )  # Only accept public Moxfield deck URLs.
    if not match:
        raise HTTPException(422, "Use a Moxfield deck URL or paste an exported decklist.")
    agent = os.getenv("MOXFIELD_USER_AGENT")  # Direct access can require Moxfield's approval.
    if not agent:
        raise HTTPException(
            422,
            "Use Export on Moxfield, then paste the decklist here. Direct URL access is not configured.",
        )
    try:
        result = fetch(
            "https://api2.moxfield.com/v3/decks/all/" + match[1], agent=agent
        )  # Never fetch a user-selected hostname.
        boards = result.get("boards", result)  # Support both Moxfield board layouts.
        rows = []  # Import the cards intended for the deck.
        for name in (
            "commanders",
            "mainboard",
            "companions",
        ):  # Ignore the considering list and sideboard on URL import.
            board = boards.get(name, {})  # Some decks have no commander or companion.
            for entry in board.get("cards", board).values():  # Iterate the cards in this board.
                card = entry["card"]  # Read the actual printing referenced by Moxfield.
                rows.append(
                    (int(entry["quantity"]), {"id": card["scryfall_id"]})
                )  # Preserve its Scryfall ID.
        return rows
    except (
        URLError,
        OSError,
        ValueError,
        KeyError,
        TypeError,
        AttributeError,
    ) as exc:  # Private decks and upstream changes share the export fallback.
        raise HTTPException(
            422, "Could not read that deck. Export it from Moxfield and paste the text here."
        ) from exc


def matches(card, key):
    if "id" in key:  # Match exact Moxfield printings.
        return card["id"] == key["id"]
    if (
        "set" in key and card["set"].casefold() != key["set"].casefold()
    ):  # Keep expansion-specific requests exact.
        return False
    if "collector_number" in key:  # Printing numbers can include letters or symbols.
        return card["collector_number"].casefold() == key["collector_number"].casefold()
    names = [
        card["name"],
        *(face["name"] for face in card.get("card_faces", [])),
    ]  # Accept either face of a split card.
    return key["name"].casefold() in [
        name.casefold() for name in names
    ]  # Compare names independent of capitalization.


@router.post("/deck")
def import_deck(deck: Deck, request: BrowserRequest):
    rate_limit(request, "deck", 6, 60)  # Imports can fan out to several upstream lookups.
    source = deck.text.strip()  # Ignore surrounding whitespace from the clipboard.
    rows = (
        public_deck(source) if source.startswith(("http://", "https://")) else identifiers(source)
    )  # Select the appropriate parser.
    if not 1 <= len(rows) <= 300 or any(
        not 1 <= qty <= 999 for qty, _ in rows
    ):  # Bound public deck data as well as pasted text.
        raise HTTPException(422, "Import 1–300 card lines, with 1–999 copies on each line.")
    result = []  # Add nothing to the user's draft until every card resolves.
    for start in range(0, len(rows), 75):  # Scryfall allows 75 identifiers per collection request.
        chunk = rows[start : start + 75]  # Keep quantities alongside their lookup keys.
        data = scryfall("/cards/collection", {"identifiers": [key for _, key in chunk]})[
            "data"
        ]  # Resolve printings in bulk.
        for qty, key in chunk:  # Responses may arrive in a different order from their identifiers.
            card = next(
                (card for card in data if matches(card, key)), None
            )  # Match each card to its original quantity.
            if not card:
                label = " ".join(key.values())  # Tell the user which line needs correction.
                raise HTTPException(422, f"Card or printing not found: {label}. No cards were added.")
            result.append({"card": printing(card), "qty": qty})  # Keep the original printing and count.
    with database() as db:  # Register all resolved printings for server-side checkout.
        save_cards(db, [row["card"] for row in result])
    return result
