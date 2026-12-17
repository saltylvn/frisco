# Frisco

Revenue call intelligence pipeline: stereo sales-call recordings → Whisper transcript → MEDDICC score → a proposed HubSpot update the deal owner approves in Slack. Portfolio proof for Docker, Kubernetes, KEDA, RabbitMQ, Helm and observability.

Design: `docs/spec.md` (v0.4, approved 2026-12-17). Methodology: `docs/build-methodology.md`. Decisions: `docs/decisions.md`.

## Differs from the default stack (`~/Builder/playbook/stack/default-stack.md`)
- **Python 3.12**, not TypeScript: FastAPI, Pydantic, pinned with `uv`. One package `frisco`, entrypoints `frisco api | score | transcribe`.
- **No Next.js, Vercel, Neon, Inngest or Strands.** Postgres and RabbitMQ run in Docker Compose (M1) and the local cluster (M2+). A Neon project `frisco` exists from an earlier start and is unused.
- **Workflow, not agents:** fixed steps run by code; the model only scores and drafts next steps. No `src/agents/`.
- **Kubernetes:** k3d on the MacBook (M2 chip), kind in CI, Helm only. Third-party add-ons live in `deploy/addons/` (one pinned chart + values file each) so Terraform can wrap them later.
- Two images: `frisco` (slim: api, scorer) and `frisco-transcriber` (adds faster-whisper).

## Rules
- Domain logic (rubric, verifier, risk rules, proposal diff, stale check, stereo merge) is pure functions with no I/O; adapters stay thin.
- Queue messages carry ids only; ack after commit; every stage idempotent.
- Dry-run default; no CRM write without the deal owner's approval; allow-listed fields only.
- The transcript is untrusted text: never logged, wrapped as data in prompts, model has no tools.
- Scripted demo calls only; no real customer audio.
- Repo is public: no secrets, tokens or personal data in code, fixtures or logs.
- Never push to `main`; branch and PR. Factory tickets live in `saltylvn/the-factory` with label `project:frisco`.
