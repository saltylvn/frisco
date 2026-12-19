# Brand images

| File | Size | Use |
|---|---|---|
| `frisco-social-preview.png` | 1280×640 | GitHub repo social preview (Settings → General → Social preview); also unfurls on LinkedIn. Styled after `docs/images/pipeline.svg` |
| `frisco-social-architecture.png` | 1280×640 | Alternate preview with the cluster architecture diagram |
| `frisco-project-4x3@2x.png` | 3200×2400 (4:3) | LinkedIn Projects media |
| `../../site/og.png` | 1200×630 | `og:image` for the demo site |

Sources: `social-pipeline.html` for the social preview, `frisco-visuals.html` (`?v=social` or `?v=project`) for the architecture images, `og-demo.html` for the demo-site card. Re-render with `node docs/brand/render.js` (Playwright).

Brand colors only (periwinkle and mint lead, burgundy and amber), no logo wordmark or silhouette. The diagram is the v0.4 target architecture from `docs/spec.md`; the "built so far" box and milestone chips say what exists today. Update them as milestones land.
