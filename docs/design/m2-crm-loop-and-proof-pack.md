# Design: M2 HubSpot + Slack for real, M2.5 Proof pack

Status: proposed 2026-12-19, for the Commander's approval; revised the same day with the accuracy rules and time savers below · Spec: `../spec.md` (v0.4, milestone order revised 2026-12-19) · Builds on: `m0-m1-walking-skeleton.md`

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

### Accuracy rules (pure domain, tested)
A wrong CRM field costs more than a missing one, because the forecast trusts it. So Frisco proposes less, and only what it can prove.

| Rule | Why |
| --- | --- |
| Every proposed field carries a quote the verifier found in the transcript; no quote, no proposal | the rep can check each change in one glance, and nothing is invented |
| Stage is picked from the account's real pipeline (read from HubSpot), only moves forward, and never to Closed Won or Closed Lost | a stage outside the pipeline breaks reports; closing a deal stays the rep's call |
| MEDDICC scores only go up from a call; a lower score becomes a risk flag, not a write | a letter not discussed on this call is not evidence it got worse |
| Next-step date and close date are proposed only when the call states one; relative dates ("next Friday") are resolved against the call date, and an ambiguous date is not proposed | dates drive the forecast and the at-risk rules, so a guess is worse than a blank |
| Stale check per field: a field the rep changed since the proposal is dropped and re-proposed, never overwritten | the rep's own edit always wins |
| `frisco report` shows how often reps edit or untick each field | a field reps keep fixing points at the prompt or rule to tune next |

### Time savers
The rep's whole job is one tap. Everything else Frisco writes for them.

- **One message, one tap.** Approve writes everything that is ticked. Each field has a checkbox, so dropping one field needs no modal; Edit is only for changing a value.
- **Call note on the deal, automatic.** As soon as a call is scored, one HubSpot note on the deal timeline: a short summary, the next steps, and the verified quotes per MEDDICC letter, and the Slack message says it was added. Reps stop writing call notes. A note records what was said and changes no field, so it needs no tap (decision 2026-12-19).
- **Next-step task.** On approval, one HubSpot task for the next step, due on the next-step date, assigned to the deal owner.
- **Nudge, then expire.** No click after 4 hours: one reminder in the same thread. No click after 48 hours: the proposal expires and is marked stale, so an old draft never lands on a deal that moved on.

The next-step task is part of the approved diff; the note is not. Each is written once per call (idempotent by call id), and dry-run skips both.

**M2.5:** SQL files under `src/frisco/report/sql/` and a `frisco report` command that prints pipeline hygiene (MEDDICC coverage by deal, no economic buyer past a set stage, no next-step date) and run metrics (upload to approved update in minutes, approve / edit / reject rate, quote verification rate, tokens and cost per call). Every number comes from rows Frisco already writes.

Alternatives: thin `httpx` calls to the two HubSpot endpoints instead of the official client (fewer dependencies, but the spec chose the official SDK for contract stability); Slack HTTP endpoints instead of Socket Mode (needs a public URL; Socket Mode runs on a laptop).

## Not doing
Salesforce, n8n or Zapier webhooks (M5, optional). Emails to prospects. Autonomous writes. A web review screen. Real customer data: the HubSpot account is a developer test account with fictional deals.

## Risks and guardrails
- **Writes:** owner check, allow-list, accuracy rules, stale check and idempotency are pure functions with tests; dry-run default; the HubSpot private app has deal read and write, pipeline read, note and task write scopes only (plus schema write, used only by `frisco crm setup`). One note and one task per approved call, nothing else beyond the allow-listed deal properties.
- **Secrets:** HubSpot token, Slack bot and app tokens live in a local `.env` (gitignored) and, from M5 (Kubernetes), Kubernetes Secrets. None in the repo, fixtures or logs. CI uses fakes and recorded responses only; no network.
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
6. GH-270: Apply stage: approvals and CRM write log tables, call note and next-step task, stale re-propose, risk flags · agent-ok · blocked by GH-267, GH-268, GH-269, GH-274, GH-255
7. GH-271: M2 end-to-end: fakes in CI, `make e2e-live` against the test accounts by hand · agent-ok · blocked by GH-270
8. GH-272: `frisco report`: pipeline hygiene, run metrics and per-field edit rate in SQL · agent-ok · blocked by GH-270
9. GH-273: Record the 2-minute demo video and put measured numbers in the README · human · blocked by GH-271, GH-272
10. GH-274: Stated dates and a call summary in the call score (date resolver, schema, rules fallback) · agent-ok · blocked by GH-254
