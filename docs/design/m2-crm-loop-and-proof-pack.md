# Design: M2 HubSpot + Slack for real, M2.5 Proof pack

Status: proposed 2026-12-19, for the Commander's approval · Spec: `../spec.md` (v0.4, milestone order revised 2026-12-19) · Builds on: `m0-m1-walking-skeleton.md`

## Objective
The deal owner approves a proposal in Slack and the allow-listed fields land on the deal in a HubSpot test account; then `frisco report` shows pipeline hygiene and measured numbers from real runs on the golden calls.

## Situation
M1 is in progress: pure domain (quote verifier, stereo merge, MEDDICC rubric, rules scorer, `proposal_diff` over `ALLOWED_DEAL_FIELDS = ("dealstage", "next_step")`), Postgres (`calls`, `transcripts`, `scores`, `proposals`, `trace`) and local storage are merged. Open M1 tickets: RabbitMQ adapter (GH-251), transcribe stage (GH-253), score stage (GH-254), intake API with a stored dry-run Block Kit payload (GH-255). Nothing calls HubSpot or Slack yet.

## Concept
Ports and adapters, as in M1. Two new ports, `CrmPort` (read a deal, update deal properties) and `ChatPort` (post a proposal, post a risk flag), each with a HubSpot or Slack adapter and an in-memory fake for tests. The policy that decides whether a write may happen is pure domain code; adapters only move bytes.

1. After scoring, `frisco-api` reads the deal from HubSpot, stores the deal snapshot with the proposal, and posts the proposal to the deal owner in Slack (Socket Mode, Block Kit: diff, quotes, Approve / Edit / Reject).
2. A click is accepted only from the Slack user mapped to the deal's HubSpot owner (`config/owners.toml`, owner id to Slack user id; no email lookups).
3. Approve or Edit runs the apply step: re-read the deal; if any proposed field changed since the snapshot, re-propose instead of writing (stale check); otherwise write only the approved diff, only allow-listed properties, keyed by call id so a retry writes once; log before and after values.
4. After an approved write, rule-based risk checks run and post to `#deal-risk`.
5. Dry-run stays the default (`FRISCO_DRY_RUN=1`): the whole flow runs and logs, and the HubSpot write is skipped.

MEDDICC lands on the deal as seven custom deal properties (`frisco_meddicc_<letter>`, score 0 to 3), created once in the test account by `frisco crm setup`, and added to the allow-list.

**M2.5:** SQL files under `src/frisco/report/sql/` and a `frisco report` command that prints pipeline hygiene (MEDDICC coverage by deal, no economic buyer past a set stage, no next-step date) and run metrics (upload to approved update in minutes, approve / edit / reject rate, quote verification rate, tokens and cost per call). Every number comes from rows Frisco already writes.

Alternatives: thin `httpx` calls to the two HubSpot endpoints instead of the official client (fewer dependencies, but the spec chose the official SDK for contract stability); Slack HTTP endpoints instead of Socket Mode (needs a public URL; Socket Mode runs on a laptop).

## Not doing
Salesforce, n8n or Zapier webhooks (M5, optional). Emails to prospects. Autonomous writes. A web review screen. Real customer data: the HubSpot account is a developer test account with fictional deals.

## Risks and guardrails
- **Writes:** owner check, allow-list, stale check and idempotency are pure functions with tests; dry-run default; the HubSpot private app has deal read and write scopes only (plus schema write, used only by `frisco crm setup`).
- **Secrets:** HubSpot token, Slack bot and app tokens live in a local `.env` (gitignored) and, from M3, Kubernetes Secrets. None in the repo, fixtures or logs. CI uses fakes and recorded responses only; no network.
- **Untrusted text:** transcript text never logged; Slack messages carry the quotes the verifier accepted, nothing else from the transcript. The injection golden call must never change the stage, now checked end to end through the apply step.
- **Reversibility:** every write logs the before value, so a write can be undone by hand from the log.
- **LLM layers:** unchanged from M1 (no RAG, embeddings, tools, MCP or agents). Evals: the golden calls through the full loop; observability: trace rows for each new step (post, click, stale, apply, risk).
- **Cost:** $0. HubSpot developer test accounts and a Slack free workspace.

## Tickets
1. GH-265: Audit M2 tools and set up the HubSpot test account and Slack app · human
2. GH-266: Pure domain: write policy (owner check, allow-list with MEDDICC properties, stale check, idempotency key) · agent-ok
3. GH-267: Pure domain: at-risk rules · agent-ok
4. GH-268: HubSpot adapter behind `CrmPort`, fake, and `frisco crm setup` · agent-ok · blocked by GH-265, GH-266
5. GH-269: Slack approval app behind `ChatPort`: post, Approve / Edit / Reject, owner check · agent-ok · blocked by GH-265, GH-266
6. GH-270: Apply stage: approvals and CRM write log tables, stale re-propose, risk flags · agent-ok · blocked by GH-267, GH-268, GH-269, GH-255
7. GH-271: M2 end-to-end: fakes in CI, `make e2e-live` against the test accounts by hand · agent-ok · blocked by GH-270
8. GH-272: `frisco report`: pipeline hygiene and run metrics in SQL · agent-ok · blocked by GH-270
9. GH-273: Record the 2-minute demo video and put measured numbers in the README · human · blocked by GH-271, GH-272
