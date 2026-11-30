<script>
  import Saturn from "./Saturn.svelte"; // Share the original globe and independently orbiting ASCII rings.
  import { onMount, tick } from "svelte"; // Restore the account and return focus after dialog changes.
  import Catalog from "./Catalog.svelte"; // Search and select Scryfall printings.
  import Queue from "./Queue.svelte"; // Show quantities and independent sheet counters.
  import Dialog from "./Dialog.svelte"; // Use accessible native modals.
  import SignIn from "./SignIn.svelte"; // Handle email one-time codes.
  import ImportDeck from "./ImportDeck.svelte"; // Import Moxfield lists and links.
  import PickCard from "./PickCard.svelte"; // Configure a printing before adding it.
  import Icon from "./Icon.svelte"; // Draw the compact workshop icons.
  import { api, loadDraft, countCards, euros } from "./shared.js"; // Share requests, persistence and arithmetic.

  let prices = null; // Keep the current per-finish prices returned by FastAPI.
  let priceError = ""; // Offer a retry if the live rates cannot be loaded.
  let draft = loadDraft(); // Recover the saved order or create an empty one.
  let email = null; // Hold the verified address returned by FastAPI.
  let modal = ""; // Select the open dialog, if any.
  let selected; // Hold the exact printing displayed in the picker.
  let page = "workshop"; // Default to the catalog and order builder.
  let orders = []; // Keep receipts for the signed-in account.
  let historyBusy = false; // Show a loading state while fetching receipts.
  let historyError = ""; // Keep history errors next to the retry action.
  let busy = false; // Freeze checkout edits while the order is being saved.
  let orderError = ""; // Show checkout errors beside the submit button.
  let notice = ""; // Announce successful edits and orders to the visitor.
  let accountError = ""; // Explain sign-in restoration or sign-out errors.
  let sessionReady = false; // Enable account actions after checking the cookie.
  let historyVersion = 0; // Ignore a response belonging to an earlier session.
  let opener; // Restore keyboard focus to the button that opened a dialog.
  $: totalCents = prices
    ? draft.items.reduce((sum, row) => sum + row.qty * prices[row.finish], 0)
    : null; // Reprice the draft on every edit.
  $: {
    try {
      localStorage.setItem("mtg-layer3fun.draft", JSON.stringify(draft)); // Save quantities, printings and the checkout retry key.
    } catch {
      /* Draft still works in memory. */
    }
  } // Persist each edit.
  function open(name, card) {
    opener = document.activeElement; // Remember the control that launched the dialog.
    selected = card; // Pass the requested printing to the picker.
    modal = name; // Remember where focus should return.
  }
  async function close() {
    modal = ""; // Dismiss the active dialog.
    await tick(); // Wait for Svelte to update the DOM.
    if (opener?.isConnected) opener.focus(); // Return to the launching button when available.
  }
  async function navigate() {
    page = location.hash === "#orders" ? "orders" : "workshop"; // Let Back, Forward and direct links restore navigation.
    if (page === "orders" && email) await readOrders(); // Fetch history only for a signed-in visitor.
  }
  async function loadPrices() {
    prices = null; // Prevent checkout until the current quote is available.
    priceError = ""; // Clear the last price-loading error.
    try {
      prices = await api("prices");
    } catch {
      // Use the current server-side rates for every visitor.
      priceError = "Could not load card prices.";
    } // Preserve the draft and offer a retry.
  }
  onMount(() => {
    loadPrices(); // Show the cost before the visitor signs in.
    navigate(); // Reflect the current hash immediately.
    api("me")
      .then((user) => {
        email = user.email; // Restore the address from the server-side session.
        if (page === "orders" && email) readOrders(); // Fetch receipts only on the history page.
      })
      .catch((e) => (accountError = e.message))
      .finally(() => (sessionReady = true)); // Restore the session without blocking the catalog.
  });
  async function readOrders() {
    const version = ++historyVersion; // Ignore results from an earlier user or tab change.
    historyBusy = true; // Show the order-history loading state.
    historyError = ""; // Show current request state.
    try {
      const data = await api("orders"); // Fetch receipts for the current session.
      if (version === historyVersion) orders = data; // Ignore a response that arrived after sign-out.
    } catch (e) {
      if (version === historyVersion) {
        historyError = e.message; // Explain why the receipt fetch failed.
        if (e.status === 401) email = null; // Ask the visitor to sign in after session expiry.
      }
    } finally {
      if (version === historyVersion) historyBusy = false;
    } // Avoid exposing old account data after sign-out.
  }
  function replace(items) {
    draft = { key: crypto.randomUUID(), items }; // Bind a new retry key to the edited draft.
    orderError = ""; // Clear the previous checkout error.
    notice = ""; // An edit starts a new checkout attempt.
  }
  function addRows(rows) {
    if (busy) throw new Error("Please wait for the current order to finish."); // Do not mutate a submitting draft.
    const items = draft.items.map((row) => ({ ...row })); // Apply the entire change to a copy.
    for (const row of rows) {
      const existing = items.find(
        (item) => item.card.id === row.card.id && item.finish === row.finish,
      ); // Combine identical printing and finish.
      if (existing) {
        existing.qty += row.qty; // Accumulate duplicate card lines.
      } else {
        items.push({ ...row }); // Start a distinct order line.
      }
    }
    if (
      items.length > 300 ||
      items.some(
        (row) => !Number.isInteger(row.qty) || row.qty < 1 || row.qty > 999,
      )
    )
      throw new Error(
        "An order supports 300 lines and up to 999 copies per printing and finish.",
      );
    replace(items); // Save all validated additions together.
    close(); // Return to the page that launched the dialog.
    notice =
      countCards(rows) +
      (countCards(rows) === 1 ? " card added" : " cards added") +
      " to your order."; // Confirm a completed edit.
  }
  function update(row, qty) {
    const items = qty
      ? draft.items.map((item) => (item === row ? { ...item, qty } : item)) // Edit just this printing and finish.
      : draft.items.filter((item) => item !== row); // A removal discards the selected line.
    replace(items); // Save the edited draft with a fresh checkout key.
  }
  function signedIn(address) {
    email = address; // Use the newly verified address.
    accountError = ""; // Clear previous account errors.
    close(); // Return to the page that launched the dialog.
    if (page === "orders") readOrders(); // Restore the original workflow.
  }
  async function signOut() {
    try {
      await api("auth/logout", {}); // Revoke the server-side session.
      email = null; // Return the page to guest mode.
      orders = []; // Remove the previous account's receipts from memory.
      historyVersion++; // Invalidate any outstanding receipt request.
      historyBusy = false; // Clear the history loading state.
      notice = ""; // Remove the previous action confirmation.
      accountError = ""; // Clear previous account errors.
      close(); // Return to the page that launched the dialog.
    } catch (e) {
      accountError = e.message; // Display the account error.
    } // Show an actual sign-out failure.
  }
  async function submit() {
    if (!email) {
      open("login"); // Open the email-code dialog.
      return;
    } // Checkout always requires a verified identity.
    if (busy || totalCents === null) return; // Submit only after the price is available.
    busy = true; // Disable repeat submissions.
    orderError = ""; // Freeze draft edits during submission.
    try {
      const items = draft.items.map((row) => ({
        id: row.card.id,
        qty: row.qty,
        finish: row.finish,
      })); // Send IDs and choices only.
      const order = await api("orders", {
        key: draft.key,
        items,
        expected_total_cents: totalCents,
      }); // Reuse this key when a response is lost.
      replace([]); // Clear the draft only after the server accepts the order.
      notice = "Order " + order.id + " received.";
      location.hash = "orders"; // Clear only after durable acceptance.
    } catch (e) {
      orderError = e.message; // Keep the entire draft on any failure.
      if (e.status === 409) await loadPrices(); // Show the revised quote for a fresh confirmation.
      if (e.status === 401) {
        email = null; // Return the page to guest mode.
        open("login"); // Open the email-code dialog.
      } // Resume a draft after session expiration.
    } finally {
      busy = false; // Re-enable the form.
    } // Re-enable order actions.
  }
</script>

<!-- Track native hash navigation, including browser Back and Forward. -->
<svelte:window on:hashchange={navigate} />
<!-- The fixed artwork belongs to every page and stays clear of clicks and keyboard focus. -->
<Saturn />
<!-- Keep branding, the two work areas and account access available on every page. -->
<header>
  <div class="header-inner">
    <a class="brand" href="#workshop" aria-label="MTG Layer3Fun home">
      <span class="brand-icon"><Icon name="layers" size={33} /></span><span>
        MTG <b>Layer3Fun</b>
      </span>
    </a>
    <nav aria-label="Main navigation">
      <a
        href="#workshop"
        class:active={page === "workshop"}
        aria-current={page === "workshop" ? "page" : undefined}
      >
        <Icon name="grid" size={15} />Workshop
      </a><a
        href="#orders"
        class:active={page === "orders"}
        aria-current={page === "orders" ? "page" : undefined}
      >
        <Icon name="history" size={16} />My orders
      </a>
    </nav>
    <button
      class="account secondary"
      disabled={!sessionReady || busy}
      on:click={() => open(email ? "account" : "login")}
    >
      <Icon name="user" size={15} />
      {email ? "Account" : "Sign in"}
    </button>
  </div>
</header>
<main>
  {#if accountError && !modal}<p class="error" role="alert">
      {accountError}
    </p>{/if}
  {#if page === "workshop"}
    <!-- Place the editable order next to search on desktop and below it on mobile. -->
    <div class="workspace">
      <Catalog
        pick={(card) => open("card", card)}
        openImport={() => open("import")}
      /><Queue
        items={draft.items}
        {prices}
        {totalCents}
        {priceError}
        {loadPrices}
        {email}
        {busy}
        {update}
        {submit}
        error={orderError}
      />
    </div>
  {:else}
    <!-- Order history lives under its own bookmarkable navigation target. -->
    <section class="history">
      <div class="section-head"><h1>My orders<span>.</span></h1></div>
      {#if !sessionReady}<p>Loading account…</p>
      {:else if !email}<div class="history-empty">
          <Icon name="lock" size={28} />
          <h2>Sign in to see your orders</h2>
          <button class="primary" on:click={() => open("login")}
            >Sign in with email</button
          >
        </div>
      {:else if historyBusy}<p>Loading orders…</p>
      {:else if historyError}<p class="error" role="alert">{historyError}</p>
        <button class="secondary" on:click={readOrders}>Retry</button>
      {:else if !orders.length}<div class="history-empty">
          <Icon name="bag" size={30} />
          <h2>No orders yet</h2>
          <a class="primary" href="#workshop">Open workshop</a>
        </div>
      {:else}
        {#each orders as order}
          <!-- Expand a saved order to read its exact printings, finishes and copies. -->
          <details class="order-detail">
            <summary>
              <strong>{order.id}</strong><span>
                {new Date(order.created * 1000).toLocaleDateString()} · {countCards(
                  order.items,
                )} cards · {euros(order.total_cents)} ·
                <b class="order-status">{order.status}</b>
              </span>
            </summary>
            {#each order.items as row}<div class="history-row">
                <div>
                  <strong>{row.card.name}</strong><small>
                    {row.card.set} #{row.card.number} · {row.finish} · {euros(
                      row.unit_cents,
                    )} each
                  </small>
                </div>
                <span>×{row.qty} · {euros(row.qty * row.unit_cents)}</span>
              </div>{/each}
          </details>
        {/each}
      {/if}
    </section>
  {/if}
  <!-- A dismissible status confirms edits and submissions without moving focus. -->
  {#if notice}<div class="toast" role="status">
      <Icon name="check" size={16} />{notice}<button
        aria-label="Dismiss notification"
        class="iconbtn"
        on:click={() => (notice = "")}
      >
        <Icon name="close" size={14} />
      </button>
    </div>{/if}
</main>
<!-- Credit the card data and artists. -->
<footer>
  <span>
    MTG Layer3Fun <br />
    Card data from
    <a href="https://scryfall.com" rel="noreferrer" target="_blank">Scryfall</a
    >. Magic: The Gathering © Wizards of the Coast.
  </span>
</footer>
{#if modal}
  <!-- Mount only the dialog selected by the current action. -->
  <Dialog
    title={modal === "card"
      ? selected.name
      : modal === "import"
        ? "Import decklist"
        : modal === "account"
          ? "Your account"
          : "Sign in"}
    {close}
  >
    {#if modal === "login"}<SignIn {signedIn} />
    {:else if modal === "import"}<ImportDeck {addRows} />
    {:else if modal === "card"}<PickCard card={selected} {addRows} />
    {:else}<div class="form">
        <p>Signed in as <strong>{email}</strong></p>
        {#if accountError}<p class="error" role="alert">
            {accountError}
          </p>{/if}<button class="secondary" on:click={signOut}>
          Sign out
        </button>
      </div>{/if}
  </Dialog>
{/if}
