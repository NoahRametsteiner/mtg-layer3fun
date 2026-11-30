# MTG Layer3Fun

A self-hosted proxy card workshop for friends. Svelte uses classic reactive declarations and FastAPI serves both the API and the built frontend. SQLite stores orders in a Docker volume. Your SMTP server delivers sign-in codes and order notifications.

## Start with Docker

1. Extract the archive and open a terminal in the directory containing `compose.yaml`.
2. Edit the supplied `.env`. Set `SMTP_HOST`, `SMTP_PORT`, `SMTP_SECURITY`, `SMTP_USER`, `SMTP_PASSWORD`, `MAIL_FROM` and `ORDER_EMAIL`. Use the inbox that should receive orders for `ORDER_EMAIL`. The archive's starter configuration contains placeholder mail settings.
3. Build and start the service.

   ```sh
   docker compose up -d --build
   ```

4. Point your existing HTTPS reverse proxy at `http://127.0.0.1:8000` on the Docker host. Keep `COOKIE_SECURE=true` for your friends' site. For an HTTP test on the host itself, set `COOKIE_SECURE=false`, rerun the Compose command and open `http://localhost:8000`.

The default port binding is loopback. If your reverse proxy runs in a separate container, put both services on a shared Docker network and use `http://workshop:8000` from the proxy. To count login requests by visitor IP behind a proxy, set Uvicorn's `FORWARDED_ALLOW_IPS` in `.env` to the trusted proxy's address and have the proxy overwrite incoming forwarded headers.

## Upgrade an existing installation

Keep your current `.env`, Compose project name and database volume. From the parent of the existing project, extract the update with the private settings excluded.

```sh
unzip -o mtg-layer3fun.zip -x 'mtg-layer3fun/.env'
cd mtg-layer3fun
docker compose up -d --build
```

On the first startup, the upgrade records €0.40 per Non Foil card and €0.50 per Foil or Surge Foil card on every previously unpriced order. It freezes these amounts even if you already configured different prices for new orders. Existing email delivery status is preserved.

## Edit card prices

Set the following keys in `.env`. Add them to an existing installation's file if needed. Use whole euro cents per card.

```dotenv
PRICE_NON_FOIL_CENTS=40
PRICE_FOIL_CENTS=50
PRICE_SURGE_FOIL_CENTS=50
```

After a price edit, run `docker compose up -d` to recreate the service with the new environment. The three defaults also work when an older `.env` omits the keys. The order builder displays the running total above checkout. For example, nine Non Foil cards and nine Foil cards total **€8.10** at the starting prices. Each submitted order stores its own unit prices and total for history and email delivery.

## Place an order

- Browse featured printings or search by name or Scryfall syntax, such as `sol ring set:cmm`. Each result identifies its set and collector number.
- Select a printing, inspect its faces, choose a finish and enter the number of copies. The draft is saved in that browser.
- Fill each finish independently. Four Foil Sol Rings and five Foil Counterspells fill one sheet. Four Non Foil and five Foil cards leave two incomplete sheets. An unused finish can stay at zero.
- Sign in using the six-digit code sent to the buyer's email. A code expires after ten minutes and can be used once. After signing in, select **Place order**.
- **My orders** lists that email address's orders. Expand one to see every printing, finish and quantity. The workshop owner receives a separate plain-text email grouped by finish with sheet counts and printing links. Payment is handled separately.

## Import a Moxfield deck

Choose **Import decklist**, paste a Moxfield text export, select the finish and add the deck. Include set codes and collector numbers to keep artwork variants. Bare names use the printing Scryfall resolves for that name.

```text
4 Sol Ring (CMM) 410
5 Counterspell (MH2) 267
```

Every pasted card line is included, including sideboard lines if you paste them. The chosen proxy finish applies to the entire import. An unresolved card leaves the draft intact. To mix finishes, import separate groups or select individual cards from the catalog.

For public deck URLs, configure your own Moxfield-approved `MOXFIELD_USER_AGENT` and recreate the container. URL import includes the mainboard, commanders and companions. Moxfield may restrict server access or change its deck endpoint. The text-export path also works for private decks you can export.

## Maintain the workshop

| File | What to edit |
| --- | --- |
| `frontend/src/App.svelte` | Navigation, draft persistence, checkout and order history |
| `frontend/src/Catalog.svelte`, `PickCard.svelte`, `Queue.svelte` | Search, printing selection and sheet progress |
| `frontend/src/SignIn.svelte`, `ImportDeck.svelte` | Email login and deck import forms |
| `frontend/src/style.css` | Palette, responsive layout, font sizes and reduced-motion styles |
| `backend/pricing.py` | Load current EUR prices and snapshot order costs |
| `backend/main.py` | Email codes, sessions, server-side sheet rules and order history |
| `backend/catalog.py` | Scryfall search, rate limiting and decklist parsing |
| `backend/mail.py` | Login email delivery, owner notification format and retries |
| `backend/storage.py` | SQLite tables and catalog snapshots |
| `backend/featured.json`, `frontend/public/art/` | Nine featured Scryfall printings and their thumbnails |

Run one application worker. It coordinates the email queue and Scryfall request budget. Checkout saves the order and its pending notification together. Failed order emails remain queued across restarts. A crash immediately after SMTP acceptance can repeat an email with the same order reference. Retrying checkout reuses the same request key.

Inspect logs with `docker compose logs --tail=100 workshop`. Rebuild after editing source with `docker compose up -d --build`. Keep the `workshop-data` volume when updating the container.

To back up the live database, take a consistent SQLite snapshot, then copy it to the host.

```sh
docker compose exec -T workshop python -c "import os, sqlite3; src = sqlite3.connect(os.environ['DB_PATH']); dst = sqlite3.connect('/tmp/workshop-backup.db'); src.backup(dst); dst.close(); src.close()"
docker compose cp workshop:/tmp/workshop-backup.db ./workshop-backup.db
```

For a first live check, sign in with your own address, add nine cards in one finish and submit the order. Check both **My orders** and the configured owner inbox.

## Run the checks locally

Use Python 3.12 and Node 24. From the project directory, run the following in a Python virtual environment.

```sh
python -m pip install -r requirements.txt httpx==0.28.1
python -m unittest discover -s tests -v
cd frontend
npm ci
npm run build
```

The tests use a temporary database and capture outgoing mail. They exercise code reuse and guess limits, private history, mixed sheets, incomplete orders, repeat submissions and notification retry. Card artwork and data come from Scryfall. Individual artists are credited in the printing picker.
