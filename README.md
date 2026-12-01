# MTG Layer3Fun

A self-hosted proxy card workshop for friends. Svelte uses classic reactive declarations and FastAPI serves both the API and the built frontend. SQLite stores orders in a Docker volume. Your SMTP server delivers sign-in codes and order notifications.

## Start with Docker

1. Extract the archive and open a terminal in the directory containing `docker-compose.yaml`.
2. For a new installation, copy `.env.example` to `.env`. Edit the private `.env` file. Set `SMTP_HOST`, `SMTP_PORT`, `SMTP_SECURITY`, `SMTP_USER`, `SMTP_PASSWORD`, `MAIL_FROM` and `ORDER_EMAIL`. Use the inbox that should receive orders for `ORDER_EMAIL`. The archive's starter configuration contains placeholder mail settings.
3. The supplied service joins the existing `ext-proxy` network. Set `PUBLIC_ORIGIN` to the actual public HTTPS origin and `FORWARDED_ALLOW_IPS` to the proxy's stable IP on that network. Keep `COOKIE_SECURE=true`.

   ```sh
   docker compose up -d --build mtg-layer3fun
   ```

4. Set the proxy upstream to `http://mtg-layer3fun:8000`. The supplied Compose file also publishes port 8022 on the host. Restrict its reachability to your intended network. If your existing Compose deployment already provides a private proxy network, preserve that configuration and use your existing Compose command.

## Upgrade an existing installation

Keep your current `.env`, Compose project name, volume and local network configuration. Extract the update into a staging folder, then merge any existing Compose customizations before replacing source. Add the new settings from `.env.example` to your existing private `.env`. Rebuild with the same project name and network options you used to deploy.

On the first startup, the upgrade records €0.40 per Non Foil card and €0.50 per Foil or Surge Foil card on every previously unpriced order. It freezes these amounts even if you already configured different prices for new orders. Existing email delivery status is preserved.

## Admin access and order status

Generate a random token **on your server** with `openssl rand -hex 32`, store it as `ADMIN_TOKEN` in `.env`, and restrict the file with `chmod 600 .env`. Keep the token in your password manager. Recreate the service after editing its environment, then open `/mtg-admin` on the HTTPS website and enter the token there. Leaving it blank disables admin sign-in.

The admin page lists orders across all email addresses, newest first, with 25 per page. Expand a receipt to view printings, finishes and frozen prices. Choose **Received**, **Printing**, **Ready**, **Completed** or **Cancelled** and click **Save status**. Customers see the saved status when they reopen **My orders**. Existing orders start at **Received** on upgrade. Mark any already fulfilled orders accordingly.

The server exchanges the token for a separate one-hour Secure, HttpOnly, SameSite=Strict admin session. Signing out revokes that session. Changing `ADMIN_TOKEN` and recreating the container invalidates all earlier admin sessions.

## Cloudflare → Nginx → Docker

1. Keep the hostname proxied, enable **Full (strict)** with a valid certificate on Nginx, and keep the geo rule on the public hostname. Restrict the origin's public web listener/firewall to Cloudflare's published **IPv4 and IPv6** ranges. Check IPv6 separately even when your public DNS record uses IPv4. For origin authentication tied to your own hostname, Cloudflare also supports a custom certificate for Authenticated Origin Pulls. Handle certificate renewals using a method compatible with your origin firewall. [Cloudflare origin firewall](https://developers.cloudflare.com/fundamentals/concepts/cloudflare-ip-addresses/) · [TLS mode](https://developers.cloudflare.com/ssl/origin-configuration/ssl-modes/full-strict/) · [Authenticated Origin Pulls](https://developers.cloudflare.com/ssl/origin-configuration/authenticated-origin-pull/)
2. On Nginx, trust the `CF-Connecting-IP` header only from Cloudflare's current edge ranges. Use the real-IP module's `set_real_ip_from` directives for those CIDRs and `real_ip_header CF-Connecting-IP;`. Keep that list current. Apply the public ingress firewall to the **actual TCP peer**, before Nginx rewrites the visitor address. [Cloudflare visitor IPs](https://developers.cloudflare.com/support/troubleshooting/restoring-visitor-ips/restoring-original-visitor-ips/) · [Nginx real-IP module](https://nginx.org/en/docs/http/ngx_http_realip_module.html)
3. In the effective proxy location, preserve the public host and send the restored visitor address and the trusted TLS scheme. This is the plain Nginx location inside your existing HTTPS server block.

   ```nginx
   location / {
       client_max_body_size 256k;                     # Match FastAPI's upper bound for form and deck JSON.
       proxy_set_header Host $host;                   # Preserve the configured public hostname.
       proxy_set_header X-Forwarded-For $remote_addr; # Send the visitor IP already restored by real-IP.
       proxy_set_header X-Forwarded-Proto $scheme;    # Full (strict) reaches Nginx over HTTPS.
       proxy_pass http://mtg-layer3fun:8000;               # Forward on the private Docker network.
   }
   ```

   With **Nginx Proxy Manager**, configure the Proxy Host's public domain, upstream scheme `http`, forward hostname `mtg-layer3fun`, port `8000`, SSL certificate and **Force SSL**. Use the real-IP settings at a supported configuration scope. NPM generates its own proxy location. Inspect the effective configuration with `nginx -T` inside the NPM container and validate changes with `nginx -t`. Ensure it forwards the public Host, an HTTPS scheme, and the restored visitor as the rightmost address when using `$proxy_add_x_forwarded_for`. [NPM custom configuration](https://nginxproxymanager.com/advanced-config/#custom-nginx-configurations)
4. Identify the proxy's **single peer IP** with `docker network inspect NETWORK --format '{{range .Containers}}{{println .Name .IPv4Address .IPv6Address}}{{end}}'`, substituting the shared network name. For `FORWARDED_ALLOW_IPS` use the proxy container's address without the prefix length shown by Docker. Keep that address stable. FastAPI uses Uvicorn's verified peer information for rate limits and the HTTPS admin check. [Uvicorn proxy settings](https://uvicorn.dev/settings/#http)
5. Configure Cloudflare to **bypass cache** for `/api/*`, `/mtg-admin` and `/mtg-admin/*`, including any higher-priority cache overrides. Allow the app shell to honor its `no-store` response and cache the hashed static assets normally. Keep HTML/script rewriting off for this host if it conflicts with the app's same-origin Content Security Policy. [Cloudflare cache settings](https://developers.cloudflare.com/cache/how-to/cache-rules/settings/)

After rollout, open `/mtg-admin` in a private window, sign in over HTTPS, and compare one order's saved status with the buyer's **My orders**. Check that Nginx sees the visitor IP and that only the proxy can reach the backend from outside the Docker host.

## Edit sheet prices

Add these keys to your existing private `.env`, or edit them in the copy you made from `.env.example`. Each value is the price of one started nine-card sheet, in whole euro cents. These keys replace the old per-card `PRICE_*_CENTS` settings.

```dotenv
SHEET_PRICE_NON_FOIL_CENTS=360
SHEET_PRICE_FOIL_CENTS=450
SHEET_PRICE_SURGE_FOIL_CENTS=450
```

After a price edit, rerun your deployment’s Compose up command to recreate the service with the new environment. The three defaults also work when an older `.env` omits the keys. The order builder displays the running total above checkout. One to nine Foil cards cost **€4.50**. Ten Foil cards cost **€9.00**. One Non Foil and one Foil card cost **€8.10** together. Each new order stores the sheet count and rate per finish with its total. Historical receipts and emails use the prices recorded at checkout.

## Place an order

- Browse featured printings or search by name or Scryfall syntax, such as `sol ring set:cmm`. Each result identifies its set and collector number.
- Select a printing, inspect its faces, choose a finish and enter the number of copies. The draft is saved in that browser.
- Order any positive number of cards. Different printings share a sheet when they have the same finish. Each started sheet costs the full sheet rate. The progress bars show how many more cards fit at the same price.
- Sign in using the six-digit code sent to the buyer's email. A code expires after ten minutes and can be used once. After signing in, select **Place order**.
- **My orders** lists that email address's orders and their current status. Expand one to see every printing, finish and quantity. The workshop owner receives a separate plain-text email grouped by finish with sheet counts and printing links. Payment is handled separately.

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
| `backend/admin.py`, `frontend/src/Admin.svelte` | Admin login, order list and status updates |
| `backend/security.py`, `backend/otp.html` | Request safeguards and the branded sign-in email |
| `backend/pricing.py` | Load current EUR prices and snapshot order costs |
| `backend/main.py` | Email codes, sessions, server-side sheet rules and order history |
| `backend/catalog.py` | Scryfall search, rate limiting and decklist parsing |
| `backend/mail.py` | Login email delivery, owner notification format and retries |
| `backend/storage.py` | SQLite tables and catalog snapshots |
| `backend/featured.json`, `frontend/public/art/` | Nine featured Scryfall printings and their thumbnails |

Up to 20 new orders per customer per hour are accepted. An idempotent checkout retry returns the existing receipt. Run one application worker. It coordinates the email queue and Scryfall request budget. Checkout saves the order and its pending notification together. Failed order emails remain queued across restarts. A crash immediately after SMTP acceptance can repeat an email with the same order reference. Retrying checkout reuses the same request key.

Inspect logs with `docker compose logs --tail=100 mtg-layer3fun`. Rebuild after editing source with `docker compose up -d --build`. Keep the `workshop-data` volume when updating the container.

To back up the live database, take a consistent SQLite snapshot, then copy it to the host.

```sh
docker compose exec -T mtg-layer3fun python -c "import os, sqlite3; src = sqlite3.connect(os.environ['DB_PATH']); dst = sqlite3.connect('/app/data/workshop-backup.db'); src.backup(dst); dst.close(); src.close()"
docker compose cp mtg-layer3fun:/app/data/workshop-backup.db ./workshop-backup.db
```

For a first live check, sign in with your own address, add one card in any finish and submit the order. Check both **My orders** and the configured owner inbox.

## Run the checks locally

Use Python 3.12 and Node 24. From the project directory, run the following in a Python virtual environment.

```sh
python -m pip install -r requirements.txt httpx==0.28.1
python -m unittest discover -s tests -v
cd frontend
npm ci
npm run build
```

The tests use a temporary database and capture outgoing mail. Admin checks cover authorization, status visibility, token rotation, session expiry, rate limits and trusted proxy headers. They exercise code reuse and guess limits, private history, mixed printings, partial sheets, repeat submissions and notification retry. Card artwork and data come from Scryfall. Individual artists are credited in the printing picker.
