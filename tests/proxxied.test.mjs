import assert from 'node:assert/strict' // Use Node's built-in checks without a frontend testing dependency.
import test from 'node:test'
import { proxxiedDecklist } from '../frontend/src/shared.js'

test('copy the requested finish with each original printing, quantity and language', () => {
  const ring = { name: 'Sol Ring', set: 'CMM', number: '410', url: 'https://scryfall.com/card/cmm/410/sol-ring' }
  const rows = [
    { card: ring, qty: 6, finish: 'Foil' },
    { card: { ...ring, number: '410a', lang: 'ja' }, qty: 1, finish: 'Foil' }, // Same name and set, different artwork.
    { card: { ...ring, set: '3ED', number: '274', url: 'https://scryfall.com/card/3ed/274/de/sonnenring' }, qty: 2, finish: 'Foil' },
    { card: { ...ring, name: 'Fire // Ice', number: '001' }, qty: 4, finish: 'Non Foil' }, // Preserve a split name and leading zeros.
  ]
  assert.equal(proxxiedDecklist(rows, 'Foil'), '6x Sol Ring (cmm) 410 lang:en\n1x Sol Ring (cmm) 410a lang:ja\n2x Sol Ring (3ed) 274 lang:de')
  assert.equal(proxxiedDecklist(rows, 'Non Foil'), '4x Fire // Ice (cmm) 001 lang:en')
  assert.equal(proxxiedDecklist(rows, 'Surge Foil'), '')
  assert.throws(() => proxxiedDecklist([{ ...rows[0], card: { ...ring, number: '' } }], 'Foil'), /collector number/) // Never export a partial list.
})
