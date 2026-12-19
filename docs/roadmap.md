# Roadmap

Each milestone is a set of small PRs that merge on their own. Done-checks are in `spec.md`.

| Milestone | Outcome | Status |
|---|---|---|
| M0 Scaffold | Python package with three entrypoints; CI lint + tests green | done |
| M1 Walking skeleton (Docker Compose) | one stereo call → transcript → schema-valid proposal → dry-run Slack message | in progress |
| M2 HubSpot + Slack for real (Docker Compose) | approve writes to the test account; reject writes nothing; stale deals re-proposed; at-risk deals flagged | planned |
| M2.5 Proof pack | `frisco report` (pipeline hygiene in SQL), measured numbers on the golden calls, 2-minute demo video | planned |
| M3 Kubernetes on the MacBook | `make up` on k3d; KEDA scales transcriber Jobs 0 → 2 → 0 | planned |
| M4 Evals + trace | golden set 15+ meets pass bars in CI; cost and latency per call | planned |
| M5 Portfolio | write-up, LinkedIn post, demo video with the cluster; optional Salesforce adapter, n8n webhook, Terraform wrapper | planned |

## Later: after M5, when the timing is right

Ideas from Tyler (2026-12-19), not yet designed or ticketed. Each reuses the same pipeline, guardrails and Postgres record.

| Next | What it does | Builds on |
| --- | --- | --- |
| M6 Zoom intake | a Zoom `recording.completed` webhook starts the pipeline with no upload step; Zoom can save one audio file per participant, which fits Frisco's one-channel-per-speaker design | intake API, transcriber |
| M7 Buyer signals | website visit, meeting booked and demo attended become deal activity and a stage move by rule (booked: demo scheduled; attended: demo completed), and the rep is told in Slack | HubSpot adapter, write policy, Slack |
| M8 Frisco MCP and Slack Q&A | an MCP server with read-only tools (deal summary, deal timeline, at-risk deals by owner) over HubSpot and Frisco's own record of proposals, approvals, writes and flags; a Slack bot uses it so a rep or leader can ask "where is the Halvorsen deal?" | Postgres record, HubSpot adapter, `frisco report` |
| M9 Pipeline dashboard | an installable web app (computer, iPad, phone) per rep and team: each deal with its MEDDICC coverage, demo and call insights, and a close likelihood; quarter bookings projected against target, and what is on track, at risk or slipping; fills what HubSpot's own reports don't show | everything above; the likelihood starts as a transparent score (stage, MEDDICC coverage, activity, risk flags) and can become Tyler's own PyTorch model later |

Rules that carry over: MCP tools start read-only and return verified quotes, never transcript text; a rep sees their own deals and a leader sees the team; any write still goes through the M2 write policy; M9 needs sign-in, since today's spec has no multi-user UI. Facts (meeting booked, demo attended, activity, call note) write automatically and notify the rep; stage, close date and MEDDICC still need the rep's tap (decision 2026-12-19).
