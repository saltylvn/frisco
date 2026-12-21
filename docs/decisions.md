# Decision log

| Date | Decision | Not taken | Why |
| --- | --- | --- | --- |
| 2026-12-17 | Python throughout | Java workers | one language keeps the build small |
| 2026-12-17 | Workflow, not an agent | agent picks steps | fixed steps; agent adds risk without value |
| 2026-12-17 | RabbitMQ | Redis Streams, Postgres queue, Kafka | a skill this project proves; dead letters and KEDA scaler built in |
| 2026-12-17 | KEDA ScaledJob | HPA on a Deployment | true scale to 0, one Job per call |
| 2026-12-17 | Human approval before every CRM write | autonomous writes | trust; the selling point to sales leaders |
| 2026-12-17 | Stereo recordings for speaker labels | pyannote/WhisperX diarization | no model, no Hugging Face account, less RAM |
| 2026-12-17 | Shared volume for audio behind a storage interface | MinIO | one less service; MinIO's free edition ships no images since late 2025; interface keeps S3 open |
| 2026-12-17 | Helm only, add-ons in `deploy/addons/` | Terraform now | lean now; Terraform's Helm provider wraps the same values later |
| 2026-12-17 | One codebase, two images | one image per service | less code and CI; Whisper kept out of the slim image |
| 2026-12-17 | Risk rules inside frisco-api | separate CronJob | one less piece |
| 2026-12-17 | Judge deferred to M4 | judge in v1 | verbatim quote check catches most bad output for free |
| 2026-12-17 | MacBook (M2) first, Mac Mini later; transcriber Job cap 2 | wait for the Mac Mini | no blocker; same chart runs on both |
| 2026-12-17 | Fresh scaffold from the Factory starter; earlier local folder moved to `~/Builder/projects/_backups/frisco-2026-12-17` | reuse the TypeScript/Neon stub | design is Python with in-cluster Postgres |
| 2026-12-17 | Repo stays public | private until M3 | free Actions minutes; no secrets or real audio in the repo |
| 2026-12-17 | Build through the Factory (guarded) | build by hand | Commander's call; first product ticket through the Factory |
| 2026-12-17 | No branch protection on main | PRs required, no force-push | Commander's call; Factory rules still keep agents off main |
| 2026-12-18 | Rubric as TOML, loaded with stdlib `tomllib` | YAML (PyYAML, unaudited new dependency), JSON | Commander's call; no new dependency, comments allowed, BANT or SPICED are just another file |
| 2026-12-19 | Real HubSpot + Slack (M2) before Kubernetes (M3); add M2.5 Proof pack (SQL pipeline report, measured numbers, demo video) | Kubernetes first, as approved in v0.4 | Commander's call; Frisco is the flagship GTM engineer build, and GTM screens look for CRM integration and measured outcomes first; a working approve-to-HubSpot loop is demoable sooner |
| 2026-12-19 | On approval also write one call note and one next-step task to HubSpot; accuracy rules (quote per field, forward-only stage from the real pipeline, MEDDICC only up, stated dates only); per-field checkboxes, 4-hour nudge, 48-hour expiry | deal properties only; propose every field the model fills | Commander's call ("update HubSpot as accurately as possible while saving the sales team time"); a wrong field costs more than a missing one, and call notes are the rep's biggest manual task |
| 2026-12-19 | Facts write to HubSpot automatically and notify the rep (call note, meeting booked, demo attended, activity); judgment fields (stage, close date, next step, MEDDICC) still need the rep's one tap | approval on every write; or everything automatic with undo | Commander's call; facts can't be wrong, while stage and close date drive the forecast and the human yes is Frisco's selling point |
| 2026-12-19 | New order to match GTM Engineer postings: M2.5 widened (coverage, funnel math, adoption, SDR guide, calculator), M3 account scoring + enrichment + routing, M4 source-of-truth tables, M5 Kubernetes, M6 deal-brief agent with MCP, M7 evals, M8 portfolio | keep Kubernetes as M3; widen the Proof pack only | Commander's call; account scoring, enrichment and routing close three of the five kinds of work GTM Engineering teams ship, and give KEDA a bigger scale demo |
| 2026-12-19 | For accounts, Frisco's own analysis (score, tier, segment, reasons) and the first owner of an unowned account write automatically; reassigning an owned account needs a tap. Companies only, no person-level enrichment | approve every account write; enrich contacts | same facts-versus-judgment rule as calls; a public repo holds no personal data |
| 2026-12-21 | Position Frisco as the proof layer next to HubSpot's own AI: verified evidence on every field, then commit check, handoff briefs, competitor radar and coaching digest (M2.6) | keep the call-to-CRM loop as the headline | Commander's call; HubSpot's Deal Progression beta now drafts deal updates from transcripts on Professional, so the plain loop is no longer a gap, while a verified source per value is |
| 2026-12-21 | Not building follow-up email drafts, mutual action plans, sequencer personalization, a close-likelihood model or CS account health now | build them alongside | HubSpot, Gong and cheap tools already cover them, or they need a buyer-facing surface or closed-deal history Frisco won't have |
| 2026-12-21 | Site and playground move to a dark-first design: burgundy-black canvas, periwinkle brand, mint for verified evidence, wide Archivo headings, bundled fonts, a stereo-call hero tied to the Slack card | keep the periwinkle light page | Tyler asked for forward, high-end visual design that follows his standing visual rules (dark signature theme, hairlines, no shadows, bundled fonts) with Frisco's colours and wordmark |
