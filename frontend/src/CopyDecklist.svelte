<script>
  import { tick } from 'svelte' // Wait until the manual copy field is visible before selecting it.
  import { finishes, proxxiedDecklist } from './shared.js' // Use the receipt's saved printings and quantities.
  export let items // Render one set of copy controls for this order.

  let message = '', manualText = '', field, copying = false // Keep feedback beside the order being copied.
  $: usedFinishes = finishes.filter((finish) => items.some((row) => row.finish === finish))

  async function copy(finish) {
    if (copying) return // Wait for the current browser clipboard operation.
    copying = true
    manualText = ''
    message = ''
    let text = ''
    try {
      text = proxxiedDecklist(items, finish) // Format every printing before modifying the clipboard.
      await navigator.clipboard.writeText(text) // Write directly within the button's click gesture.
      message = finish + ' decklist copied.'
    } catch (error) {
      if (text) { // A browser permission or clipboard API restriction still allows manual copying.
        manualText = text
        message = 'Select and copy the ' + finish + ' list below.'
        await tick()
        field?.focus()
        field?.select()
      } else {
        message = error.message // Identify the incomplete printing so the operator can resolve it.
      }
    } finally {
      copying = false
    }
  }
</script>

<!-- Place export controls above the item list so large orders are easy to copy. -->
<div class="deck-export" role="group" aria-label="Export decklist for Proxxied">
  <strong>Copy for Proxxied</strong>
  <div class="copy-buttons">
    {#each usedFinishes as finish}
      <button type="button" class="secondary" disabled={copying} on:click={() => copy(finish)}>Copy {finish}</button>
    {/each}
  </div>
  <small role="status">{message}</small>
  {#if manualText}
    <textarea readonly aria-label="Decklist to copy" rows="4" value={manualText} bind:this={field}></textarea>
  {/if}
</div>

<style>
  .deck-export { display: grid; gap: .55rem; margin-block: 1rem; } /* Keep each export inside its receipt. */
  .copy-buttons { display: flex; flex-wrap: wrap; gap: .5rem; } /* Wrap finish buttons on narrow screens. */
  small { color: var(--muted); } /* Leave focus on the action while announcing the result. */
  small:empty { margin-top: -.55rem; } /* Avoid an extra gap before a copy has been requested. */
</style>
