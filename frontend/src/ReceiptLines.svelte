<script>
  import { euros } from './shared.js' // Format both historical and current receipts in EUR.
  export let order // Render only the prices and quantities saved with this order.
</script>

<!-- Show a charge once per finish, even when the sheet contains several printings. -->
{#each Object.entries(order.sheet_charges || {}) as [finish, charge]}
  <div class="history-row">
    <div><strong>{finish}</strong><small>{charge.sheets} {charge.sheets === 1 ? 'sheet' : 'sheets'} × {euros(charge.rate_cents)}</small></div>
    <span>{euros(charge.sheets * charge.rate_cents)}</span>
  </div>
{/each}
<!-- Older orders have a per-card unit price on each printing. -->
{#each order.items as row}
  <div class="history-row">
    <div>
      <strong>{row.card.name}</strong><small>
        {row.card.set} #{row.card.number} · {row.finish}{#if !order.sheet_charges} · {euros(row.unit_cents)} each{/if}
      </small>
    </div>
    <span>×{row.qty}{#if !order.sheet_charges} · {euros(row.qty * row.unit_cents)}{/if}</span>
  </div>
{/each}
