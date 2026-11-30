<script>
  import { finishes, countCards, euros } from './shared.js' // Use the same finish names as checkout.
  import Icon from './Icon.svelte' // Keep sheet, account and delete actions recognizable.
  export let items, email, update, submit, busy, error // Render draft state and let the parent save edits.
  export let prices, totalCents, priceError, loadPrices // Read the current quote and retry failed loads.
  $: total = countCards(items) // Count every selected copy.
  $: tally = finishes.map((name) => countCards(items.filter((row) => row.finish === name))) // Count independently per stock.
  $: ready = total > 0 && tally.every((n) => n % 9 === 0) // All active finishes must fill their own sheets.
</script>

<!-- Keep the physical sheet constraints visible alongside the catalog. -->
<aside class="queue">
  <div class="section-head">
    <h2><Icon name="layers" size={22} />Your order</h2>
    <span class="counter">{total} {total === 1 ? 'card' : 'cards'}</span>
  </div>
  {#if items.length}
    <!-- Show each selected printing and allow independent quantities per finish. -->
    <div class="queue-lines">
      {#each items as row (row.card.id + row.finish)}
        <div class="queue-line">
          <strong>{row.card.name}</strong><small>
            {row.card.set} #{row.card.number} · {row.finish}
          </small>
          <div class="line-actions">
            <label>
              Copies <input
                aria-label={'Copies of ' + row.card.name + ' in ' + row.finish}
                type="number"
                min="1"
                max="999"
                value={row.qty}
                disabled={busy}
                on:change={(e) => {
                  const n = e.currentTarget.valueAsNumber
                  if (Number.isInteger(n) && n >= 1 && n <= 999) update(row, n)
                  else e.currentTarget.value = row.qty
                }}
              />
            </label>
            <button
              class="iconbtn"
              disabled={busy}
              aria-label={'Remove ' + row.card.name + ' in ' + row.finish}
              on:click={() => update(row, 0)}
            >
              <Icon name="close" size={15} />
            </button>
          </div>
        </div>
      {/each}
    </div>
  {:else}
    <!-- Explain the first action without displaying a fictitious order. -->
    <div class="empty-order">
      <div class="empty-sheets" aria-hidden="true"><i></i><i></i><b>+</b></div>
      <strong>Your order is empty</strong><small>Add a card or import a decklist to begin.</small>
    </div>
  {/if}
  <div class="progress-title">
    <span class="meta">Sheet progress</span><span class="source">9 cards / sheet</span>
  </div>
  {#each finishes as name, i}
    <!-- Nine segments show how many positions are filled on the current sheet. -->
    <div class="finish-row">
      <div class="between">
        <span class="finish-name"><i class={'swatch f' + i}></i>{name}{#if prices}<small>{euros(prices[name])} each</small>{/if}</span><span class="mono">
          {tally[i]} <em>/ {Math.max(9, Math.ceil(tally[i] / 9) * 9)}</em>
        </span>
      </div>
      <div class="segments" aria-hidden="true">
        {#each Array(9) as _, j}<i class:filled={j < (tally[i] ? ((tally[i] - 1) % 9) + 1 : 0)}
          ></i>{/each}
      </div>
      {#if tally[i] > 0}<small>
          {tally[i] % 9
            ? 'Add ' + (9 - (tally[i] % 9)) + ' more to fill this sheet.'
            : tally[i] / 9 + ' complete sheet(s)'}
        </small>{/if}
    </div>
  {/each}
  {#if error}<p class="error" role="alert">{error}</p>{/if}
  {#if priceError}<p class="error" role="alert">{priceError} <button class="textbtn" on:click={loadPrices}>Retry</button></p>{/if}
  <!-- Keep the live quote immediately above the action for guests and signed-in buyers. -->
  <div class="order-total"><span>Order total</span><strong aria-live="polite">{totalCents === null ? '—' : euros(totalCents)}</strong></div>
  <!-- Guests can sign in at any time. Submission requires a full, nonempty draft. -->
  <button class="checkout" disabled={busy || (email && (!ready || totalCents === null))} on:click={submit}>
    <Icon name={email ? 'bag' : 'lock'} size={16} />{busy
      ? 'Submitting…'
      : email
        ? 'Place order'
        : 'Sign in to order'}
  </button>
</aside>
