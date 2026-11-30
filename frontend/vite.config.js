import { defineConfig } from 'vite' // Load Vite's configuration helper.
import { svelte } from '@sveltejs/vite-plugin-svelte' // Compile Svelte components into browser assets.

export default defineConfig({
  plugins: [svelte({ compilerOptions: { runes: false } })], // Enforce classic Svelte reactivity.
  server: { proxy: { '/api': 'http://127.0.0.1:8000' } }, // Send development API calls to FastAPI.
})
