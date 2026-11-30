<script>
  import { onMount } from "svelte"; // Load the initial catalog once the component mounts.
  import { api } from "./shared.js"; // Use the FastAPI Scryfall gateway.
  import Icon from "./Icon.svelte"; // Draw catalog controls.
  export let pick, openImport; // Open the printing picker or deck importer in the parent.
  let query = "",
    active = "",
    cards = [],
    page = 1,
    shown = 30,
    more = false,
    total = 0; // Track server and visible pages separately.
  let busy = false,
    error = "",
    request = 0; // Ignore stale responses when searches change.
  async function load(term, nextPage = 1) {
    const sequence = ++request; // Assign this search its own response generation.
    busy = true; // Disable repeat submissions.
    error = ""; // Show a loading indicator and remove stale errors.
    try {
      const data = term
        ? await api("cards?" + new URLSearchParams({ q: term, page: nextPage }))
        : { cards: await api("featured") };
      if (sequence !== request) return; // A more recent query already owns the screen.
      cards = nextPage === 1 ? data.cards : [...cards, ...data.cards]; // Replace new searches or append another page.
      shown = nextPage === 1 ? 30 : Math.min(shown + 10, cards.length); // Show compact groups of nine printings.
      active = term; // Record the query shown in the grid.
      page = nextPage; // Remember the last downloaded page.
      total = data.total ?? cards.length; // Report the provider's total when supplied.
      more = !!data.more; // Keep the result summary accurate.
    } catch (e) {
      if (sequence === request) error = e.message; // Display only the newest search error.
    } finally {
      // Preserve existing results on a failed search.
      if (sequence === request) busy = false;
    } // Only the current query releases the loading state.
  }
  function showMore() {
    if (shown < cards.length)
      shown = Math.min(shown + 10, cards.length); // Reveal printings already downloaded.
    else load(active, page + 1); // Request the next Scryfall page only when needed.
  }
  onMount(() => {
    load("");
  }); // Featured printings and their thumbnail art are bundled on the server.
</script>

<!-- Group search, import and exact printing selection in one catalog. -->
<section class="catalog" aria-labelledby="catalog-title">
  <div class="section-head">
    <h1 id="catalog-title">Card catalog</h1>
    <button class="secondary" on:click={openImport}>
      <Icon name="import" size={16} />Import decklist
    </button>
  </div>
  <!-- Search on submission so every keystroke does not consume an API call. -->
  <form
    class="search"
    role="search"
    on:submit|preventDefault={() => load(query.trim())}
  >
    <Icon name="search" size={19} /><input
      aria-label="Search Magic cards"
      placeholder="Search cards by name or Scryfall syntax…"
      bind:value={query}
      maxlength="220"
    />
    <button class="search-submit" disabled={busy}>Search</button>
  </form>
  <!-- Announce loading and results without moving keyboard focus. -->
  <div class="result-head">
    <span class="meta" aria-live="polite">
      {busy
        ? "Loading printings…"
        : active
          ? total + " matching printings"
          : "Featured printings"}
    </span>
    {#if active}<button
        class="textbtn"
        on:click={() => {
          query = "";
          load("");
        }}
      >
        Reset search
      </button>{:else}<span class="source">via Scryfall</span>{/if}
  </div>
  {#if error}<p class="error" role="alert">{error}</p>{/if}
  {#if !busy && !error && !cards.length}<p>
      No printings found. Try another card name or set code.
    </p>{/if}
  <!-- Each tile opens the full printing, finish and quantity controls. -->
  <div class="tiles">
    {#each cards.slice(0, shown) as card (card.id)}
      <button
        class="tile"
        on:click={() => pick(card)}
        aria-label={"Select " + card.name + ", " + card.set + " " + card.number}
      >
        <div class="tile-art">
          {#if card.art}<img src={card.art} alt="" loading="lazy" />{/if}
        </div>
        <div class="tile-foot">
          <div>
            <h3>{card.name}</h3>
            <small class="mono"
              >{card.set} <span> / </span> #{card.number}</small
            >
          </div>
          <span class="tile-add"><Icon name="plus" size={16} /></span>
        </div>
      </button>
    {/each}
  </div>
  {#if shown < cards.length || more}<button
      class="secondary more"
      disabled={busy}
      on:click={showMore}
    >
      Show more printings
    </button>{/if}
</section>
