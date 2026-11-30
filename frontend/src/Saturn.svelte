<script>
  import { onMount } from 'svelte' // Start animation once the original artwork and canvas are available.

  let still,
    canvas,
    moving = false // Keep the original image visible until a moving frame is ready.
  const centerX = 548,
    centerY = 272,
    radius = 209 // Sphere geometry in the original 1100 × 536 artwork.
  const tilt = -0.29,
    flatten = 0.24 // Use the inclination and viewing angle of the existing rings.
  const cosTilt = Math.cos(tilt),
    sinTilt = Math.sin(tilt) // Reuse the same projection for every character.
  const glyphWidth = 6,
    glyphHeight = 8 // The original artwork uses a 6 × 8 pixel character grid.

  function prepare(ctx) {
    const { width, height } = canvas // Work in the PNG's native 1100 × 536 coordinate system.
    ctx.drawImage(still, 0, 0) // Read the original ASCII art just once.
    const original = ctx.getImageData(0, 0, width, height)
    const globe = new Uint32Array(original.data.buffer) // One packed RGBA value per original pixel.
    const ringInk = new Uint32Array(globe.length) // Temporarily isolate the orange pixels.
    for (let i = 0; i < globe.length; i++) {
      const byte = i * 4 // Color channels identify orange without relying on machine byte order.
      if (original.data[byte] > original.data[byte + 1] + 32 && original.data[byte + 3]) {
        ringInk[i] = globe[i]
        globe[i] = 0 // Leave the gray sphere intact and remove only ring ink.
      }
    }
    const glyphs = [] // Keep one small stamp per near-side character; mirror it to reconstruct the far side.
    for (let y = 2; y + glyphHeight <= height; y += glyphHeight) {
      for (let x = 2; x + glyphWidth <= width; x += glyphWidth) {
        const dx = x + glyphWidth / 2 - centerX,
          dy = y + glyphHeight / 2 - centerY
        const across = dx * cosTilt + dy * sinTilt // Undo the inclination of the source image.
        const depth = (-dx * sinTilt + dy * cosTilt) / flatten // Recover the face-on ring coordinates.
        if (depth <= 0) continue // Only the near semicircle has a complete view of the original glyphs.
        const offsets = [],
          colors = []
        for (let row = 0; row < glyphHeight; row++) {
          for (let col = 0; col < glyphWidth; col++) {
            const offset = row * width + col // Precompute each ink pixel's offset from the glyph origin.
            const color = ringInk[y * width + x + offset]
            if (color) {
              offsets.push(offset)
              colors.push(color)
            } // Transparent pixels require no work per frame.
          }
        }
        if (colors.length) glyphs.push({ across, depth, offsets, colors }) // Keep each ASCII character upright as it moves.
      }
    }
    const frame = ctx.createImageData(width, height) // Allocate one reusable output buffer for the whole animation.
    return { globe, glyphs, frame, pixels: new Uint32Array(frame.data.buffer) }
  }

  onMount(() => {
    if (!window.matchMedia) return // Keep the still image in renderers without motion preferences.
    const preference = window.matchMedia('(prefers-reduced-motion: reduce)')
    let layers,
      ctx,
      frame,
      last = null,
      phase = 0 // Keep the orbit position stable when a tab is hidden.

    function paint(angle) {
      layers.pixels.set(layers.globe) // Restore the stationary globe and clear the previous ring position.
      const c = Math.cos(angle),
        s = Math.sin(angle) // Apply one orbital phase to the whole band.
      for (const glyph of layers.glyphs) {
        const across = glyph.across * c - glyph.depth * s // Rotate the position in the face-on ring plane.
        const depth = glyph.across * s + glyph.depth * c
        const dx = across * cosTilt - depth * flatten * sinTilt // Project the path into the original tilted ellipse.
        const dy = across * sinTilt + depth * flatten * cosTilt
        for (let side = -1; side <= 1; side += 2) {
          if (side * depth < 0 && dx * dx + dy * dy < radius * radius) continue // The globe hides the far arc.
          const left = Math.round(centerX + side * dx - glyphWidth / 2),
            top = Math.round(centerY + side * dy - glyphHeight / 2)
          const start = top * canvas.width + left // The original rings fit completely within the image bounds.
          for (let n = 0; n < glyph.offsets.length; n++) {
            layers.pixels[start + glyph.offsets[n]] = glyph.colors[n] // Stamp the original ink sharply, with its original alpha.
          }
        }
      }
      ctx.putImageData(layers.frame, 0, 0) // Upload one finished frame rather than drawing hundreds of individual glyphs.
    }

    function animate(now) {
      if (last === null) last = now // Resume where the visitor left off.
      if (now - last >= 1000 / 30) {
        // Cap the moving backdrop at 30 frames per second.
        phase = (phase + ((now - last) * 2 * Math.PI) / 38000) % (2 * Math.PI) // One full orbit every 38 seconds.
        last = now
        paint(phase)
      }
      frame = requestAnimationFrame(animate)
    }

    function sync() {
      cancelAnimationFrame(frame)
      last = null // Cancel any previous loop before changing modes.
      moving = false // The original still is also the reduced-motion version.
      if (preference.matches || document.hidden || !still.complete || !still.naturalWidth) return
      ctx = canvas.getContext('2d') // Browsers without a canvas keep the supplied PNG.
      if (!ctx) return
      layers ??= prepare(ctx) // Reuse cached ink layers when the page becomes visible again.
      paint(phase)
      moving = true
      frame = requestAnimationFrame(animate)
    }
    still.addEventListener('load', sync) // Handle both a freshly downloaded and a cached image.
    preference.addEventListener('change', sync)
    document.addEventListener('visibilitychange', sync)
    sync()
    return () => {
      cancelAnimationFrame(frame) // Stop drawing when the backdrop is removed.
      still.removeEventListener('load', sync)
      preference.removeEventListener('change', sync)
      document.removeEventListener('visibilitychange', sync)
    }
  })
</script>

<!-- The wrapper retains the workshop's existing mobile and desktop sizing and gentle drift. -->
<div class="site-backdrop" aria-hidden="true">
  <div class="orbit" class:moving>
    <img bind:this={still} src="/orbit.png" width="1100" height="536" alt="" />
    <canvas bind:this={canvas} width="1100" height="536"></canvas>
  </div>
</div>

<style>
  .orbit img {
    display: block;
    width: 100%;
    height: auto;
  } /* Preserve the original artwork's aspect ratio. */
  .orbit canvas {
    position: absolute;
    inset: 0;
    width: 100%;
    height: 100%;
    visibility: hidden;
  } /* Use identical bounds for both versions. */
  .orbit.moving canvas {
    visibility: visible;
  } /* Show the first rendered frame without flashing a blank canvas. */
  .orbit.moving img {
    visibility: hidden;
  } /* The still image continues to size the wrapper. */
</style>
