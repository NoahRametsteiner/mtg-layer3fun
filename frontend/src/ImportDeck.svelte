<script>
  import { onDestroy } from 'svelte' // Ignore an import result after its dialog is dismissed.
  let dismissed = false // Track whether the user still wants this import.
  onDestroy(() => { dismissed = true }) // Leave the draft intact if the user closes this form.
  import { api, finishes } from './shared.js' // Resolve decklists and offer all three proxy finishes.
  export let addRows // Merge a completed import into the draft in one operation.
  let text = '',
    finish = finishes[0],
    busy = false,
    error = '' // Track input and selected print stock.
  async function submit() {
    if (busy) return // Submit each pasted list only once.
    busy = true // Disable submission while resolving cards.
    error = '' // Prevent double imports and clear previous errors.
    try {
      const result = await api('deck', { text }) // Resolve card IDs and quantities on the server.
      if (dismissed) return // A closed importer must not alter the order.
      addRows(result.map((row) => ({ ...row, finish }))) // Apply the chosen stock to all imported cards.
    } catch (e) {
      error = e.message // Display the service's explanation.
    } finally {
      // Keep the original decklist available to fix or retry.
      busy = false // Re-enable the form.
    } // Release the submit action.
  }
</script>

<!-- Accept both Moxfield clipboard exports and approved public deck URLs. -->
<form class="form" on:submit|preventDefault={submit}>
  <p>
    In Moxfield, export your deck as text and paste it below. Include set codes and collector
    numbers to keep exact printings.
  </p>
  <label>
    Decklist or public Moxfield URL<textarea
      bind:value={text}
      required
      maxlength="30000"
      rows="6"
      placeholder={'4 Sol Ring (CMM) 410\n5 Island'}></textarea>
  </label>
  <small>
    Text imports include every pasted card line. URL imports include the main deck, commanders and
    companions when direct access is configured.
  </small>
  <!-- Select one stock for this import before adding it. -->
  <label>
    Finish<select bind:value={finish}>
      {#each finishes as name}<option value={name}>{name}</option>{/each}
    </select>
  </label>
  {#if error}<p role="alert" class="error">{error}</p>{/if}
  <button class="primary" disabled={busy || !text.trim()}>
    {busy ? 'Resolving cards…' : 'Add deck to order'}
  </button>
</form>
