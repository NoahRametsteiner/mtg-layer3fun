<script>
  import { tick } from 'svelte' // Wait for the code field to appear before focusing it.
  import { api } from './shared.js' // Use the same authenticated API as checkout.
  import Icon from './Icon.svelte' // Identify the email-code workflow.
  export let signedIn // Notify the parent after verification.
  let email = '',
    code = '',
    sent = false,
    busy = false,
    error = '',
    codeField // Keep form state local to this dialog.
  async function submit(resend = false) {
    if (busy) return // Ignore duplicate submissions.
    busy = true // Disable repeat submissions.
    error = '' // Clear the last error before contacting the server.
    try {
      if (sent && !resend) {
        const user = await api('auth/verify', { email, code }) // Exchange the email code for a session cookie.
        signedIn(user.email) // Restore the user's order workflow.
      } else {
        await api('auth/code', { email }) // Send a fresh code through the owner's SMTP service.
        sent = true // Switch the form to verification.
        code = '' // Discard any older code in the input.
        await tick() // Wait for Svelte to update the DOM.
        codeField?.focus() // Move focus to the new step.
      }
    } catch (e) {
      error = e.message // Display the service's explanation.
    } finally {
      // Keep the form available for correction or retry.
      busy = false // Re-enable the form.
    } // Re-enable input after the request.
  }
</script>

<!-- Submit either the email request or the code verification step. -->
<form class="form" on:submit|preventDefault={() => submit()}>
  <p>
    {sent
      ? 'Enter the six-digit code sent to ' + email + '.'
      : 'Enter your email to receive a one-time sign-in code.'}
  </p>
  {#if sent}
    <!-- Pass the pattern as a JavaScript string so Svelte keeps the six-digit quantifier in the HTML. -->
    <label>
      Verification code<input
        bind:this={codeField}
        bind:value={code}
        placeholder="000000"
        inputmode="numeric"
        autocomplete="one-time-code"
        pattern={'[0-9]{6}'}
        maxlength="6"
        required
      />
    </label>
  {:else}
    <!-- Browser email validation gives immediate feedback. -->
    <label>
      Email address<input
        bind:value={email}
        type="email"
        autocomplete="email"
        placeholder="you@example.com"
        required
      />
    </label>
  {/if}
  {#if error}<p class="error" role="alert">{error}</p>{/if}
  <!-- Lock the action while a request is in flight. -->
  <button class="primary" disabled={busy}>
    <Icon name="mail" />{busy ? 'Please wait…' : sent ? 'Verify and sign in' : 'Email me a code'}
  </button>
  {#if sent}
    <!-- Let the user correct the destination or request another code after the cooldown. -->
    <div class="between">
      <button
        type="button"
        class="textbtn"
        disabled={busy}
        on:click={() => {
          sent = false
          error = ''
        }}
      >
        Change email
      </button><button type="button" class="textbtn" disabled={busy} on:click={() => submit(true)}>
        Resend code
      </button>
    </div>
  {/if}
</form>
