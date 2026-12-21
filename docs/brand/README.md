# Brand images

| File | Size | Use |
|---|---|---|
| `frisco-social-preview.png` | 1280×640 | GitHub repo social preview (Settings → General → Social preview); also unfurls on LinkedIn |
| `frisco-project-4x3@2x.png` | 3200×2400 (4:3) | LinkedIn Projects media |
| `../../site/og.png` | 1200×630 | `og:image` for the demo site |

Sources: `frisco-visuals.html` (`?v=social` or `?v=project`) for the two engineering images, `og-demo.html` for the demo-site card. Re-render with `node docs/brand/render.js` (Playwright).

Brand colors only (periwinkle and mint lead, burgundy and amber), no logo wordmark or silhouette. The diagram is the v0.4 target architecture from `docs/spec.md`; the "built so far" box and milestone chips say what exists today. Update them as milestones land.

## Wordmark

`frisco-wordmark.svg` is the script "Frisco" from the original logo art, traced to a single path with `fill="currentColor"`. It is the brand logo in the demo site's nav and the playground header. The kid silhouette is not part of the logo.
