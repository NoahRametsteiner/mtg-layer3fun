<script>
  export let name // Choose the line drawing needed by the surrounding control.
  export let size = 18 // Scale icons without changing their stroke weight.
  const paths = {
    // Keep the small icon set local and style it with the current text color.
    layers: 'm2 7 10-5 10 5-10 5z M2 12l10 5 10-5 M2 17l10 5 10-5', // Three stacked sheets.
    cards: 'M7 4h12a1 1 0 0 1 1 1v14H7z M4 8v14h12', // Overlapping card outlines.
    history: 'M4 6h16v15H4z M8 3v6 M16 3v6 M8 13h8 M8 17h5', // A list of saved orders.
    user: 'M16 7a4 4 0 1 1-8 0 4 4 0 1 1 8 0 M4 21v-2a8 8 0 0 1 16 0v2', // Account silhouette.
    search: 'M17 10a7 7 0 1 1-14 0 7 7 0 1 1 14 0 M15 15l6 6', // Magnifying glass.
    import: 'M12 2v13 m-5-5 5 5 5-5 M4 15v6h16v-6', // Deck import tray.
    plus: 'M12 5v14 M5 12h14', // Add a card or a copy.
    close: 'm6 6 12 12 M18 6 6 18', // Close or remove.
    minus: 'M5 12h14', // Subtract a copy.
    bag: 'M4 7h16l1 14H3z M8 8V6a4 4 0 0 1 8 0v2', // Order bag.
    grid: 'M3 3h7v7H3z M14 3h7v7h-7z M3 14h7v7H3z M14 14h7v7h-7z', // Workshop navigation.
    lock: 'M5 10h14v11H5z M8 10V6a4 4 0 0 1 8 0v4', // Sign-in requirement.
    check: 'm4 12 5 5L20 6', // Complete sheet.
    mail: 'M2 5h20v14H2z M2 6l10 8L22 6', // Email verification.
    info: 'M21 12a9 9 0 1 1-18 0 9 9 0 0 1 18 0 M12 11v6 M12 7v1', // Instruction or help.
  }
</script>

<!-- Decorative icons inherit accessible names from their containing controls. -->
<svg
  width={size}
  height={size}
  viewBox="0 0 24 24"
  fill="none"
  stroke="currentColor"
  stroke-width="1.65"
  stroke-linecap="round"
  stroke-linejoin="round"
  aria-hidden="true"
>
  <path d={paths[name]} />
</svg>
