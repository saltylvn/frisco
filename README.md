# Frisco

**Every sales call becomes an evidence-backed CRM update the rep approves in one tap.**

Drop sales calls in; Kubernetes scales from 0 to N workers; each rep gets a MEDDICC-scored HubSpot update in Slack to approve; nothing touches the CRM without a human yes. Call intelligence that used to need an enterprise contract, built for a small team on HubSpot.

![One sales call in, one approved CRM update out](docs/images/pipeline.svg)

**Live demo:** [frisco-demo-sigma.vercel.app](https://frisco-demo-sigma.vercel.app), an interactive walkthrough of one scripted call (simulated data; source in `site/`).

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
| M2 Kubernetes | `make up` on k3d; KEDA scales Jobs 0 → 2 → 0 on Grafana | planned |
| M3 HubSpot + Slack for real | approve writes to a test account; reject writes nothing | planned |
| M4 Evals + trace | golden set of 15+ calls meets pass bars in CI; cost and latency per call | planned |
| M5 Portfolio | demo video and write-up | planned |

Built so far: the `frisco` package and CI, the quote verifier, the stereo transcript merge, the first scripted golden call, and the demo site. In review: the Postgres layer and MEDDICC scoring.

## Docs

| Doc | What's in it |
| --- | --- |
| [`docs/value.md`](docs/value.md) | the problem, what changes for each role, why it can be trusted |
| [`docs/architecture.md`](docs/architecture.md) | pipeline, components, reliability, Kubernetes, guardrails, testing |
| [`docs/how-its-built.md`](docs/how-its-built.md) | design-first process: spec, decisions, milestones, gated tickets |
| [`docs/spec.md`](docs/spec.md) | the approved design plan (v0.4) |
| [`docs/decisions.md`](docs/decisions.md) | every decision, with the option not taken |
| [`docs/roadmap.md`](docs/roadmap.md) | milestones and status |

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
