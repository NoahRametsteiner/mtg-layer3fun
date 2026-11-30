<script>
  import { onMount } from 'svelte' // Open the native modal once it exists.
  import Icon from './Icon.svelte' // Draw the close control.
  export let title // Supply the accessible dialog name.
  export let close // Let the parent clear its modal state.
  let dialog // Bind the native element for focus trapping and Escape support.
  onMount(() => {
    dialog.showModal()
  }) // The browser traps focus and restores it when closed.
</script>

<!-- Native dismissal, the close button and programmatic closing share one callback. -->
<dialog bind:this={dialog} aria-label={title} on:close={close}>
  <!-- Put the name and close action at the top of every modal. -->
  <div class="dialog-head">
    <h2>{title}</h2>
    <button class="iconbtn" aria-label="Close dialog" on:click={() => dialog.close()}>
      <Icon name="close" />
    </button>
  </div>
  <!-- Render the current form or printing picker. -->
  <slot />
</dialog>
