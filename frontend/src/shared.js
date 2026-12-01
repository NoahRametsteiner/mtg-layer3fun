export const finishes = ['Non Foil', 'Foil', 'Surge Foil'] // Keep the print options in their production order.
export const countCards = (rows) => rows.reduce((sum, row) => sum + row.qty, 0) // Count copies, including repeats.

export const cardsPerSheet = 9 // Each finish uses its own nine-card stock.
export const sheetCount = (copies) => Math.ceil(copies / cardsPerSheet) // Charge each started sheet once.

const euroFormat = new Intl.NumberFormat(undefined, { style: 'currency', currency: 'EUR' }) // Follow the visitor's number formatting.
export const euros = (cents) => euroFormat.format(cents / 100) // Convert cents only when displaying a price.

export function proxxiedDecklist(items, finish) {
  return items.filter((row) => row.finish === finish).map(({ card, qty }) => {
    if (!card.set || card.number == null || card.number === '') {
      throw new Error('Missing set or collector number for ' + card.name + '.') // Never silently substitute different art.
    }
    // Older receipts kept the language in Scryfall's /card/set/number/language/name URL.
    const savedLanguage = card.url?.match(/^https?:\/\/(?:www\.)?scryfall\.com\/card\/[^/?#]+\/[^/?#]+\/([a-z]{2,3})\//i)?.[1]
    const language = card.lang || savedLanguage || 'en' // English Scryfall URLs omit the language segment.
    return `${qty}x ${card.name} (${card.set.toLowerCase()}) ${card.number} lang:${language}` // Preserve suffixes and alternate printings.
  }).join('\n') // One printing per line, ready to paste into Proxxied.
}

export async function api(path, body) {
  const options =
    body === undefined
      ? {}
      : {
          // GET for reads, JSON POST for writes.
          method: 'POST',
          headers: { 'Content-Type': 'application/json' }, // FastAPI accepts JSON for all actions.
          body: JSON.stringify(body), // Serialize only the fields supplied by the caller.
        }
  const response = await fetch('/api/' + path, options) // Send same-origin session cookies automatically.
  const data = await response.json() // Both success and validation errors contain JSON.
  if (!response.ok) {
    // Turn HTTP errors into readable messages in the responsible form.
    const message =
      typeof data.detail === 'string' ? data.detail : 'Check the values and try again.'
    throw Object.assign(new Error(message), { status: response.status }) // Preserve expired-session status.
  }
  return data // Give the component the validated response.
}

export function loadDraft() {
  try {
    const draft = JSON.parse(localStorage.getItem('mtg-layer3fun.draft')) // Restore the last unfinished order.
    if (
      draft?.key &&
      Array.isArray(draft.items) &&
      draft.items.every(
        (row) =>
          row.card?.id && finishes.includes(row.finish) && Number.isInteger(row.qty) && row.qty > 0
      )
    )
      return draft
  } catch {
    /* Private browsing and older drafts can make storage unavailable. */
  }
  return { key: crypto.randomUUID(), items: [] } // A fresh key makes checkout safe to retry.
}
