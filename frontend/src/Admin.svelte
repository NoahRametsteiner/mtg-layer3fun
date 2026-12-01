<script>
  import Saturn from './Saturn.svelte' // Share the original globe and independently orbiting ASCII rings.
  import { onMount } from 'svelte' // Check the server-side admin session when the page opens.
  import { api, countCards, euros } from './shared.js' // Use the same receipt and EUR formatting as My orders.
  import CopyDecklist from './CopyDecklist.svelte' // Export the exact printings on this admin receipt.
  import ReceiptLines from './ReceiptLines.svelte' // Share saved price details with the other receipt view.
  import Icon from './Icon.svelte' // Keep the admin interface consistent with the workshop.

  let signedIn = false,
    loading = true,
    busy = false // Distinguish session checks from form submissions.
  let token = '',
    error = '',
    notice = '' // Keep the entered token only in the form until submission.
  let orders = [],
    statuses = [],
    choices = {} // Store the visible page and unsaved status selections.
  let overview = null // Keep workshop-wide counts separate from the current page.
  let page = 1,
    more = false // Fetch older orders in groups of 25.
  const https = location.protocol === 'https:' // Keep the master credential off an unencrypted connection.

  function clearOrders() {
    signedIn = false // Require a fresh server session before showing any records.
    orders = []
    overview = null // Clear private figures on sign-out or session expiry.
    choices = {}
    notice = '' // Remove customer data from this view.
  }

  async function load(number = page, keepEdits = false) {
    loading = true
    error = '' // Keep pagination and mutations in a single request at a time.
    try {
      const data = await api('admin/orders?page=' + number) // The server validates the admin cookie on every read.
      // Keep other unsaved selections after a save only while their original status still matches.
      const pending = keepEdits ? orders.filter((row) => row.status !== choices[row.id]) : []
      const nextChoices = Object.fromEntries(data.orders.map((row) => [row.id, row.status]))
      for (const row of pending) {
        if (nextChoices[row.id] === row.status) nextChoices[row.id] = choices[row.id]
      }
      overview = data.overview
      orders = data.orders
      statuses = data.statuses
      more = data.more
      page = number // Apply only a successful page load.
      choices = nextChoices // Each selector starts at its saved or still-valid pending status.
      signedIn = true // Orders are visible only after a successful authorization check.
    } catch (e) {
      if (e.status === 401)
        clearOrders() // Handle an expired or revoked admin session.
      else error = e.message // Leave the last successful page available for a retry.
    } finally {
      loading = false
    }
  }
  onMount(() => {
    load(1)
  }) // A direct visit or refresh restores the cookie-backed session.

  async function login() {
    if (!https || busy) return // A production admin token is submitted only over HTTPS.
    busy = true
    error = '' // Ignore accidental duplicate submissions.
    try {
      await api('admin/login', { token }) // Exchange the secret for a short-lived HttpOnly session.
      token = ''
      await load(1) // Clear the master token and fetch the newest orders.
    } catch (e) {
      error = e.message
    } finally {
      token = ''
      busy = false
    } // Clear the input even when the token was incorrect.
  }

  async function logout() {
    busy = true
    error = '' // Wait for server-side revocation.
    try {
      await api('admin/logout', {})
      clearOrders()
    } catch (e) {
      if (e.status === 401) clearOrders()
      else error = e.message
    } finally {
      busy = false
    }
  }

  async function save(order) {
    if (busy || loading) return // Serialize status changes from this browser tab.
    busy = true
    error = ''
    notice = '' // Keep each result next to the order list.
    try {
      const result = await api('admin/orders/' + encodeURIComponent(order.id) + '/status', {
        previous: order.status,
        status: choices[order.id], // Detect a concurrent edit in another tab.
      })
      orders = orders.map((row) => (row.id === order.id ? { ...row, status: result.status } : row)) // Display the confirmed status.
      notice = order.id + ' marked ' + result.status + '.'
      await load(page, true) // Refresh counts and production needs after the committed change.
    } catch (e) {
      if (e.status === 401) clearOrders() // Remove the list on session expiry.
      if (e.status === 409) await load(page) // Restore the current server values before another edit.
      error = e.message
    } finally {
      busy = false
    }
  }
</script>

<svelte:head>
  <title>Order administration · MTG Layer3Fun</title><meta
    name="robots"
    content="noindex, nofollow"
  />
</svelte:head>
<!-- Reuse the same full-page animated artwork as the storefront. -->
<Saturn />
<header>
  <div class="header-inner">
    <a class="brand" href="/">
      <span class="brand-icon"><Icon name="layers" size={32} /></span>MTG Layer3Fun
    </a>
    <a class="secondary account" href="/">Workshop</a>
    {#if signedIn}<button class="secondary" on:click={logout} disabled={busy || loading}>
        Sign out
      </button>{/if}
  </div>
</header>
<main class="admin-main">
  <h1>Order administration<span>.</span></h1>
  {#if error}<p class="error" role="alert">{error}</p>{/if}
  {#if notice}<p role="status">{notice}</p>{/if}
  {#if loading && !signedIn}
    <p>Checking access…</p>
  {:else if !signedIn}
    <!-- No token is placed in a URL or saved to browser storage. -->
    <form class="form admin-signin" on:submit|preventDefault={login}>
      <label>
        Admin token<input
          type="password"
          bind:value={token}
          required
          autocomplete="current-password"
          spellcheck="false"
          disabled={!https}
        />
      </label>
      {#if !https}<p class="error">Open the HTTPS address to sign in.</p>{/if}
      <button class="primary" disabled={!https || busy}>
        {busy ? 'Signing in…' : 'Sign in as admin'}
      </button>
    </form>
  {:else}
    <div class="section-head">
      <h2 id="overview-title">Workshop overview</h2>
      <button class="secondary" disabled={busy || loading} on:click={() => load(page)}>
        Refresh
      </button>
    </div>
    {#if overview}
      <!-- These totals span the whole database, including orders on older pages. -->
      <section class="overview" aria-labelledby="overview-title">
        <dl class="overview-totals">
          <div><dt>Verified users</dt><dd>{overview.verified_users}</dd></div>
          <div><dt>Unique buyers</dt><dd>{overview.buyers}</dd></div>
          <div><dt>Total orders</dt><dd>{overview.orders}</dd></div>
          <div><dt>Order value</dt><dd>{euros(overview.order_value_cents)}<small>Excludes cancelled orders</small></dd></div>
        </dl>
        <div class="overview-breakdowns">
          <div>
            <h3>Orders by status</h3>
            <dl>{#each statuses as status}<div><dt>{status}</dt><dd>{overview.by_status[status]}</dd></div>{/each}</dl>
          </div>
          <div>
            <h3>Sheets to print</h3>
            <small>Received and Printing orders</small>
            <dl>{#each Object.entries(overview.sheets_to_print) as [finish, sheets]}<div><dt>{finish}</dt><dd>{sheets}</dd></div>{/each}</dl>
          </div>
        </div>
      </section>
    {/if}
    <div class="section-head"><h2>All orders</h2></div>
    {#if !orders.length}<p>No orders yet.</p>{/if}
    {#each orders as order (order.id)}
        {@const copies = countCards(order.items)}
      <!-- Keep printing details and the status edit attached to their order reference. -->
      <article class="order-detail admin-order">
        <details>
          <summary>
            <strong>{order.id}</strong><span>
              {order.email} · {new Date(order.created * 1000).toLocaleDateString()} · {copies} {copies === 1 ? 'card' : 'cards'} · {euros(order.total_cents)}
            </span>
          </summary>
          <CopyDecklist items={order.items} />
          <ReceiptLines {order} />
        </details>
        <form class="admin-status" on:submit|preventDefault={() => save(order)}>
          <label>
            Status <select
              aria-label={'Status for ' + order.id}
              bind:value={choices[order.id]}
              disabled={busy || loading}
            >
              {#each statuses as status}<option value={status}>{status}</option>{/each}
            </select>
          </label>
          <button
            class="secondary"
            disabled={busy || loading || choices[order.id] === order.status}
          >
            Save status
          </button>
        </form>
      </article>
    {/each}
    {#if page > 1 || more}
      <div class="between">
        <button
          class="secondary"
          disabled={page === 1 || busy || loading}
          on:click={() => load(page - 1)}
        >
          Newer orders
        </button><span>Page {page}</span><button
          class="secondary"
          disabled={!more || busy || loading}
          on:click={() => load(page + 1)}
        >
          Older orders
        </button>
      </div>
    {/if}
  {/if}
</main>
