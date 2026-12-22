# Brand images

| File | Size | Use |
|---|---|---|
| `frisco-social-preview.png` | 1280×640 | GitHub repo social preview (Settings → General → Social preview) and LinkedIn shares. Proof-layer design, matches the dark site |
| `frisco-project-4x3@2x.png` | 3200×2400 (4:3) | LinkedIn Projects media, proof-layer design |
| `frisco-social-architecture.png`, `frisco-project-architecture-4x3@2x.png` | | Earlier engineering versions with the cluster diagram |
| `frisco-social-pipeline.png` | 1280×640 | Alternate preview styled after `docs/images/pipeline.svg` (source `social-pipeline.html`) |
| `../../site/og.png` | 1200×630 | `og:image` for the demo site |

Sources: `frisco-proof-visuals.html` for the current pair (uses the site's own fonts in `site/fonts/`), `frisco-visuals.html` (`?v=social` or `?v=project`) for the two engineering images, `og-demo.html` for the demo-site card. Re-render with `node docs/brand/render.js` (Playwright).

The current pair uses the dark site palette and the script wordmark (no silhouette). The architecture images show the v0.4 target architecture from `docs/spec.md`; the "built so far" box and milestone chips say what exists today. Update them as milestones land.

## Wordmark

`frisco-wordmark.svg` is the script "Frisco" from the original logo art, traced to a single path with `fill="currentColor"`. It is the brand logo in the demo site's nav and the playground header. The kid silhouette is not part of the logo.

## Site and playground design system

The demo site (`site/index.html`) and the playground (`playground/styles.css`) share one token set. It follows the owner's standing visual rules (dark signature theme, light follows the system and can be pinned; hairline borders, 12 px radius, no drop shadows; bundled fonts; colour by meaning; every text pairing measured at WCAG AA) with Frisco's own colours and type.

| Token | Dark | Light | Meaning |
|---|---|---|---|
| canvas | `#170711` | `#F6F7FD` | page background, a burgundy-black |
| surface | `#200B17` | `#FFFFFF` | panels and cards |
| brand | `#799FF0` | `#3557B7` | periwinkle: links, focus, primary buttons (fill `#799FF0`, text `#2A0717`) |
| ev | `#A4F1CE` | `#17714A` | mint: verified buyer evidence and good |
| bad | `#FF9488` | `#B3261E` | dropped quotes, rejects, risk |
| warn | `#E9B949` | `#86600F` | amber: planned items and caution, never the brand |
| wine | `#5B0E31` | `#5B0E31` | burgundy: ink on the one periwinkle band (the scaling simulation) |

Type: Inter for text, Manrope for headings (600, two-tone: a statement, then a muted continuation), Source Code Pro for numbers, timestamps and code. These are Tyler's own font preferences. All three are bundled under `site/fonts/` and `playground/fonts/` with their OFL licence, not loaded from a font service.

The hero is the memorable moment: the scripted call drawn as a stereo waveform (rep above the line in periwinkle, buyer below it in mint). Opening a change on the Slack card lights the buyer's words where they were said, or marks the quote as not found. Status badges are a tinted pill with a shape and a word (filled dot built, half dot in build, ring planned, dotted ring later), never colour alone.

Layout (site, 2026-12-21): a product-led page in the Stripe pattern (hero headline with the product in a bordered app window, a "works with" strip, a bento of surfaces with UI mocks, a stats band, the five steps, a hands-on demo, team and stack sections, a dark engineering band with real config and evals, a final call to action with three next steps and a sitemap footer), with a Linear-like feel (near-black canvas, modest headline sizes, two-tone headings, connected cells over hairlines, pill buttons, a faint grid on the dark band). These are patterns only: no code, copy or assets from either site.
