<script>
  import { finishes } from './shared.js' // Offer the workshop's three physical finishes.
  export let card // The catalog entry identifies one exact printing.
  export let addRows // Add the requested copies to the shared draft.
  let finish = finishes[0],
    qty = 1,
    face = 0,
    error = '' // Start with one non-foil copy on the front face.
  function add() {
    try {
      addRows([{ card, finish, qty }])
    } catch (e) {
      // Keep validation shared with deck import.
      error = e.message // Display the service's explanation.
    } // Explain limits without losing the selection.
  }
</script>

<!-- Keep the physical card preview next to its order settings. -->
<div class="picker">
  <div class="card-preview">
    {#if card.faces.length}<img
        src={card.faces[face]}
        alt={card.name + ', face ' + (face + 1)}
      />{/if}
    {#if card.faces.length > 1}<button
        class="secondary"
        on:click={() => (face = (face + 1) % card.faces.length)}
      >
        Show other face
      </button>{/if}
  </div>
  <!-- Show the exact printing the owner will receive. -->
  <form class="form" on:submit|preventDefault={add}>
    <p>{card.set_name}<br /><span class="mono">{card.set} · #{card.number}</span></p>
    <label>
      Finish<select bind:value={finish}>
        {#each finishes as name}<option value={name}>{name}</option>{/each}
      </select>
    </label>
    <label>
      Copies<input type="number" bind:value={qty} min="1" max="999" step="1" required />
    </label>
    {#if error}<p class="error" role="alert">{error}</p>{/if}
    <button class="primary">Add to order</button>
    <small>
      Art by {card.artist}. <a href={card.url} target="_blank" rel="noreferrer">View on Scryfall</a>
    </small>
  </form>
</div>
