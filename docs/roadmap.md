# Roadmap

Each milestone is a set of small PRs that merge on their own. Done-checks are in `spec.md`.

| Milestone | Outcome | Status |
|---|---|---|
| M0 Scaffold | Python package with three entrypoints; CI lint + tests green | done |
| M1 Walking skeleton (Docker Compose) | one stereo call → transcript → schema-valid proposal → dry-run Slack message | in progress |
| M2 HubSpot + Slack for real (Docker Compose) | approve writes to the test account; reject writes nothing; stale deals re-proposed; at-risk deals flagged | in build (write policy and risk rules merged) |
| M2.5 Proof pack | `frisco report`: pipeline hygiene, coverage, funnel conversion and adoption in SQL; measured numbers on the golden calls; SDR guide and leader summary; coverage calculator; 2-minute demo video | planned |
| M2.6 Proof layer | every proposed value carries its verified quote and time, with evidence coverage in `frisco report`; a read-only commit check per manager before the forecast call; handoff briefs SDR to AE and AE to CS with verified commitments; competitor and objection radar; weekly coaching digest and quote library | planned (approved 2026-12-21, `design/m2.6-proof-layer.md`) |
| M2.7 ROI report and small teams | `frisco report --monthly`: hours given back from the team's own baseline, CRM data accuracy and commit-check hit rate, each with its inputs; works on HubSpot Free and Starter with a one-command install; a daily pipeline nudge per seller in Slack | planned (approved 2026-12-21, `design/m2.7-roi-report-and-small-teams.md`) |
| M2.8 Lead openings | a lost deal comes back to its owner in Slack when the condition the buyer named comes true; referral and expansion openings shown to the deal owner with the buyer's quote | planned (approved 2026-12-22, `design/m2.8-lead-openings.md`) |
| M3 Account scoring, enrichment and routing | a few thousand public company records enriched, scored against an ICP rubric with cited reasons, unowned accounts routed by territory and segment | planned |
| M4 Source-of-truth tables | SQL models in layers (raw, clean, marts) with key and null tests; agents and reports read only the marts; portable to Snowflake | planned |
| M5 Kubernetes on the MacBook | `make up` on k3d; KEDA scales transcriber and account workers 0 → N → 0 | planned |
| M6 Deal-brief agent | a pre-call Slack brief from HubSpot emails, notes and Frisco's past calls, every claim quoted, through read-only MCP tools | planned |
| M7 Evals + trace | golden calls and golden accounts meet pass bars in CI; cost and latency per item | planned |
| M8 Portfolio | write-up, LinkedIn post, demo video with the cluster; optional Salesforce adapter, n8n webhook, Terraform wrapper | planned |

Order revised 2026-12-19 to match what GTM Engineering teams ship (call intelligence, account scoring and enrichment, CRM automation, internal tools, measured impact). Design: `design/m2.5-m3-proof-pack-and-account-scoring.md`.

## Architecture principle (2026-12-21)

Every feature is a layer of one system: the shared evidence store (calls, verified quotes, deal fields, MEDDICC) is the source; retrieval searches it by meaning and returns the buyer's quote; one read-only Frisco MCP server (M6) exposes it; narrow agents each do one job with a human tap before any judgment write; triggers (call ended, stage changed, a schedule) run them. No new feature unless it reads from the shared context and saves a rep or leader measurable time. No generic chatbot, no auto-sent email, no HubSpot write without proof. Details: `design/m2.7-roi-report-and-small-teams.md`.

## Later: after M5, when the timing is right

Ideas from Tyler (2026-12-19), not yet designed or ticketed. Each reuses the same pipeline, guardrails and Postgres record.

| Next | What it does | Builds on |
| --- | --- | --- |
| Zoom intake | a Zoom `recording.completed` webhook starts the pipeline with no upload step; Zoom can save one audio file per participant, which fits Frisco's one-channel-per-speaker design | intake API, transcriber |
| Buyer signals | website visit, meeting booked and demo attended become deal activity and a stage move by rule (booked: demo scheduled; attended: demo completed), and the rep is told in Slack | HubSpot adapter, write policy, Slack |
| Slack Q&A | grows from the M6 deal-brief agent: an MCP server with read-only tools (deal summary, deal timeline, at-risk deals by owner) over HubSpot and Frisco's own record of proposals, approvals, writes and flags; a Slack bot uses it so a rep or leader can ask "where is the Halvorsen deal?" | Postgres record, HubSpot adapter, `frisco report` |
| Pipeline dashboard | an installable web app (computer, iPad, phone) per rep and team: each deal with its MEDDICC coverage, demo and call insights, and a close likelihood; quarter bookings projected against target, and what is on track, at risk or slipping; fills what HubSpot's own reports don't show | everything above; the likelihood starts as a transparent score (stage, MEDDICC coverage, activity, risk flags) and can become Tyler's own PyTorch model later |

Rules that carry over: MCP tools start read-only and return verified quotes, never transcript text; a rep sees their own deals and a leader sees the team; any write still goes through the M2 write policy; M9 needs sign-in, since today's spec has no multi-user UI. Facts (meeting booked, demo attended, activity, call note) write automatically and notify the rep; stage, close date and MEDDICC still need the rep's tap (decision 2026-12-19).
