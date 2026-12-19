# Frisco playground

Tyler's sandbox for trying Frisco's rules on scripted calls and logging product ideas. Static HTML/CSS/JS, no build step. Installable as a web app (iPhone: Safari › Share › Add to Home Screen; Mac: Safari › File › Add to Dock) and works offline.

- `domain.js`: browser copy of the pure domain rules plus the pipeline coverage calculator math (keyword rubric standing in for the model, quote verifier, stage suggestion, proposal diff, stale check, risk rules).
- `domain.test.js`: unit tests for the coverage calculator math (`node --test playground/`).
- `samples.js`: five fictional scripted calls (good, weak, at-risk, prompt injection, no deal id).
- `app.js`: UI, Slack-style approval, write log, and the ideas notebook (localStorage, export to Markdown/JSON, copy as ticket).
- `sw.js`: offline cache. Bump `VERSION` when files change.

Run locally: `python3 -m http.server -d playground 8000`. Deployed on Vercel as its own project (`frisco-playground`): Root Directory is the repo root, Output Directory `playground`, and an Ignored Build Step skips branches without `playground/`. Its headers live in the root `vercel.json`.

Once M1 runs, swap the simulation for real pipeline output. No real customer audio or data here.
