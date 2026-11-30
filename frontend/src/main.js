import { mount } from 'svelte' // Start the app with Svelte's public entry point.
import '@fontsource-variable/instrument-sans/wght.css' // Bundle the locally served interface font.
import '@fontsource/ibm-plex-mono/latin-400.css' // Bundle the technical labels and counters font.
import './style.css' // Apply the workshop's shared palette, layout and motion.
import App from './App.svelte' // Load the page and its order builder.

import Admin from './Admin.svelte' // The admin shell fetches orders only after server authorization.

const isAdmin = location.pathname.replace(/\/$/, '') === '/mtg-admin' // Support a direct bookmark or refresh.
mount(isAdmin ? Admin : App, { target: document.getElementById('app') }) // Start the requested interface.
