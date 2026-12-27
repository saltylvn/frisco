# Frisco

**The proof layer for sales teams on HubSpot and Slack: every CRM update comes with the buyer's own words, checked against the call, and the rep approves it in one tap.**

Reps update the CRM late, from memory, or not at all, and the forecast is built on that. Frisco takes the recorded call, scores it against MEDDICC, and drafts the stage, next step and MEDDICC fields with the quote behind each one. The deal owner gets that draft in Slack. Approve, and it lands in HubSpot; reject, and nothing changes. Nothing touches the CRM without a human yes.

HubSpot's own AI can now draft deal updates from transcripts too. What Frisco adds is the proof: each value carries the quote it came from, found word for word in the call, and that evidence is put to work before the forecast call (commit check), at every handoff (SDR to AE, AE to CS), in the loss review (competitor radar) and in coaching. Design: [`docs/design/m2.6-proof-layer.md`](docs/design/m2.6-proof-layer.md).

![One sales call in, one approved CRM update out](docs/images/pipeline.svg)

**Live demo:** [frisco-demo-sigma.vercel.app](https://frisco-demo-sigma.vercel.app), an interactive walkthrough of one scripted call (simulated data; source in `site/`).

## Built by a seller

Frisco is built by Tyler, a GTM and solutions engineer who spent 10 years in sales first: more than 1,500 clients delivered, over $1.2M in annual recurring revenue, President's Club six times, and seven years leading sales teams. The MEDDICC rubric ([`config/rubrics/meddicc.toml`](config/rubrics/meddicc.toml)), the CRM fields Frisco is allowed to write and the at-risk rules come from running those deals, not from a vendor's feature list. The rule that a rep approves every write comes from the same place: a sales team only adopts a tool it trusts.

## What it shows

| GTM engineering work | Where it is in Frisco |
| --- | --- |
| Automate a revenue workflow end to end | call, transcript, MEDDICC score, Slack approval, HubSpot write, at-risk flag ([architecture](docs/architecture.md)) |
| Integrate the GTM stack | HubSpot (official client, allow-listed fields), Slack (Bolt, Socket Mode), Whisper speech-to-text, an LLM behind one interface |
| Own CRM data quality | stale check before every write, owner approval, before-and-after log, a rep's own edit never overwritten |
| Turn sales methodology into rules | MEDDICC as a config file (BANT or SPICED is a new file), rule-based at-risk checks |
| Python and SQL | one Python package with pure domain functions; Postgres as the source of truth; a pipeline hygiene report (planned, M2.5) |
| AI a sales leader can trust | every quote verified word for word against the transcript, a prompt-injection test call, a golden set in CI |
| Run it like production | RabbitMQ with retries and dead letters, Docker, Kubernetes with KEDA scale-to-zero, Prometheus and Grafana |

## Why it matters

![What changes for a sales team](docs/images/before-after.svg)

Reps stop doing data entry. Managers coach from quotes, not gut feel. RevOps gets clean, consistent fields. At-risk deals are flagged before they slip. And because every quote is verified against the transcript and every write needs the deal owner's approval, it is something a sales leader can actually trust. **[The full case →](docs/value.md)**

## Designed before it was built

![Design first, then build fast with guardrails](docs/images/design-first.svg)

With AI agents writing the code, the engineering that matters is the plan: what to build, what to cut, how it fails, and what must pass before anything merges. Frisco's spec was cut to a lean v0.4 before any product code, every decision is logged with the road not taken, and the code is written by AI agents in **the Factory**, Tyler's own agent build system: a builder agent turns each small ticket into a pull request, CI tests it, a sentinel agent reviews it, and Tyler approves and merges every one. **[How it's built →](docs/how-its-built.md)**

## Architecture at a glance

A fixed workflow, not an agent: code runs every step, and the model only scores the call and drafts next steps.

- **One Python package, two images.** Pure domain functions (rubric, quote verifier, risk rules, proposal diff, stale check, stereo merge) with thin adapters for Postgres, RabbitMQ, storage, the model, HubSpot and Slack.
- **Queues that never lose or double a call.** RabbitMQ carries ids only, workers ack after commit, every stage is idempotent, and failures retry three times before a dead-letter queue.
- **Scale to zero.** KEDA `ScaledJob`s spin up one Whisper or scoring Job per queued call and drop back to zero when idle.
- **Guardrails in three layers.** Least-privilege connectors, policy (dry-run default, owner approval, allow-listed fields, stale check), and a trace of every step with no transcript text in logs.
- **Observable and portable.** Prometheus and Grafana for queue depth, latency, approval rate and cost; one Helm chart runs on k3d locally and kind in CI.

**[Full system design →](docs/architecture.md)**

## Status

| Milestone | Outcome | Status |
| --- | --- | --- |
| M0 Scaffold | package, three entrypoints, CI green, decision log | ✅ done |
| M1 Walking skeleton | one stereo call → transcript → verified proposal → dry-run Slack message, in Docker Compose | 🔨 in progress |
| M2 HubSpot + Slack for real | approve in Slack writes to a HubSpot test account; reject writes nothing; an edited deal is re-proposed | planned |
| M2.5 Proof pack | pipeline hygiene, coverage and funnel math in SQL; adoption numbers; measured results on the golden calls; SDR guide; 2-minute demo video | planned |
| M2.6 Proof layer | evidence on every field and its coverage in the report; commit check before the forecast call; SDR-to-AE and AE-to-CS handoff briefs; competitor radar; coaching digest and quote library | planned |
| M2.7 ROI report and small teams | monthly ROI report from the team's own numbers; HubSpot Free and Starter support; daily pipeline nudge in Slack | planned |
| M2.8 Lead openings | closed-lost revival when the buyer's stated condition comes true; referral and expansion openings from calls | planned |
| M3 Account scoring, enrichment and routing | a few thousand public company records enriched, scored against an ICP rubric with reasons, and routed to owners by rule | planned |
| M4 Source-of-truth tables | layered SQL models (raw, clean, marts) that agents and reports trust; portable to Snowflake | planned |
| M5 Kubernetes | `make up` on k3d; KEDA scales call and account workers 0 → N → 0 on Grafana | planned |
| M6 Deal-brief agent | before each call, a Slack brief from HubSpot emails, notes and past calls, through read-only MCP tools | planned |
| M7 Evals + trace | golden calls and golden accounts meet pass bars in CI; cost and latency per item | planned |
| M8 Portfolio | write-up and LinkedIn post; optional Salesforce adapter and n8n webhook | planned |

The CRM loop comes before Kubernetes on purpose: a working "approve in Slack, see it in HubSpot" is the part a sales team uses, so it ships first ([decision log](docs/decisions.md)).

Built so far: the `frisco` package and CI, the quote verifier, the stereo transcript merge, the first scripted golden call, the Postgres layer, the MEDDICC rubric with its rules scorer and proposal diff, the demo site, the intake API, the transcribe and score queue workers with hand-off to scoring, the dry-run Slack message, the two Docker images and the Compose stack, and the `make e2e` end-to-end check.

## Docs

| Doc | What's in it |
| --- | --- |
| [`docs/value.md`](docs/value.md) | the problem, what changes for each role, why it can be trusted |
| [`docs/architecture.md`](docs/architecture.md) | pipeline, components, reliability, Kubernetes, guardrails, testing |
| [`docs/how-its-built.md`](docs/how-its-built.md) | design-first process: spec, decisions, milestones, gated tickets |
| [`docs/spec.md`](docs/spec.md) | the approved design plan (v0.4) |
| [`docs/decisions.md`](docs/decisions.md) | every decision, with the option not taken |
| [`docs/roadmap.md`](docs/roadmap.md) | milestones and status |

## Run it end to end

With Docker (Compose 2.24.4 or newer), [uv](https://docs.astral.sh/uv/) and port 18000 free, one command:

```bash
make e2e
```

It builds both images and starts a separate `frisco-e2e` Compose project. It uploads the scripted golden call, checks the transcript, score, proposal and dry-run Slack message, restarts RabbitMQ, scores a second call, then removes the project and its volumes. No model key is needed: it uses `FRISCO_SCORER=rules`, also the Compose default. Gemini is not installed in the images yet. Nothing is sent to Slack or a CRM.

To run the stack yourself (throwaway local values; the API has no sign-in and stays on localhost):

```bash
export FRISCO_POSTGRES_PASSWORD=local-only FRISCO_RABBITMQ_PASSWORD=local-only
export FRISCO_DAILY_MODEL_CALLS=100 FRISCO_DAILY_MODEL_TOKENS=100000
make up
curl -X POST --data-binary @tests/fixtures/calls/golden-call-1.wav -H 'content-type: audio/wav' \
  'http://127.0.0.1:8000/calls?deal_id=D123&call_date=2026-06-10'
docker compose logs transcriber scorer   # ids and outcomes only
make down
```

### Sample trace

From the first CI run, 2026-12-27, scripted golden call, rules scorer (the "shown fields" line, the same seven, is cut for width):

```text
e2e step: build images: 35.1s
e2e step: start stack: 18.8s
e2e step: workers ready: 2.5s
e2e step: first call: 12.7s
call c3129d4d15a948e68e25c8d0badbe6ae: 35 segments, speakers ['prospect', 'rep']
proposed fields: ['closedate', 'frisco_meddicc_champion', 'frisco_meddicc_competition', 'frisco_meddicc_decision_process', 'frisco_meddicc_economic_buyer', 'frisco_meddicc_metrics', 'next_step_date']
e2e step: repeat upload: 0.2s
rows (calls, transcripts, scores, proposals, slack_payloads): 1|1|1|1|1
e2e step: broker restart: 12.5s
e2e step: call after restart: 12.7s
call ce0c9992fe734462b6b1f3a3d1156828: scored after the broker restart
```

## Setup

Requires [uv](https://docs.astral.sh/uv/) (Python 3.12 is installed by uv).

```bash
uv sync          # create .venv from uv.lock
uv run frisco --help
make check       # ruff (lint + format check) and pytest
make fmt         # auto-fix lint and format
```

Entrypoints (stubs until M1): `frisco api`, `frisco score`, `frisco transcribe`.
Layout: `src/frisco/domain` (pure, no I/O), `src/frisco/adapters`, `src/frisco/entrypoints` (wiring only).

Scripted demo calls only: no real customer audio, and no secrets, in this public repo.

## Intake API (GH-255 part 1)

`frisco api` serves `POST /calls` on `127.0.0.1:8000` (set `FRISCO_API_HOST` / `FRISCO_API_PORT`). It has no sign-in yet: keep it on localhost.

```
curl -X POST --data-binary @call.wav -H 'content-type: audio/wav' 'http://127.0.0.1:8000/calls?deal_id=D123&call_date=2026-12-01'
```

Needs `FRISCO_STORAGE_ROOT`, `FRISCO_DATABASE_URL`, `FRISCO_RABBITMQ_URL`. Limits: `FRISCO_MAX_AUDIO_MINUTES` (60), `FRISCO_MAX_AUDIO_BYTES` (256 MB). Stereo 16-bit WAV only; `call_date` is optional and never guessed.
