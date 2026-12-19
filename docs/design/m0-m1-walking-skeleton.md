# Design: M0 scaffold + M1 walking skeleton

Status: approved by the Commander 2026-12-17 · Spec: `../spec.md` (v0.4)

## Objective
One stereo call goes in under Docker Compose; a speaker-labelled transcript, a schema-valid MEDDICC proposal in Postgres and a dry-run Slack payload come out.

## Situation
Fresh scaffold (docs only): spec v0.4, decisions, roadmap. Repo `saltylvn/frisco` is empty and public. No Python libraries audited yet.

## Concept
Walking skeleton in ports-and-adapters shape: pure domain functions (verifier, stereo merge, rubric, rules scorer, proposal diff) with thin adapters (Postgres, RabbitMQ, local-folder storage, model). Workers are idempotent consumers that ack only after commit (ids-only messages, 3 retries, dead-letter queue).
Alternative: start directly on k3d; slower to debug, so it waits for M5 (Kubernetes).

## Not doing (M0/M1)
Kubernetes, KEDA, Helm, real Slack or HubSpot calls, the judge pass, Grafana.

## Risks and guardrails
- Dry-run default; nothing is sent to Slack or HubSpot in M1 (the Slack message is a stored Block Kit payload).
- Transcript text never logged; trace rows hold ids, step, status, duration, tokens, error summary.
- Model sees the transcript only as delimited data, has no tools, output must parse into the Pydantic schema; invalid output falls back to the rules scorer.
- Daily cap on model calls and tokens; when hit, scoring pauses.
- Scripted calls only (macOS `say`); public repo holds no secrets or real audio.
- LLM layers: no RAG, embeddings, tools, MCP or agents. Context = rubric + transcript. Evals = verbatim quote check + golden call #1 from M1; full golden set in M4.

## Tickets
1. Seed saltylvn/frisco main and install the builder and Sentinel GitHub Apps · human
2. Audit M0 tools (uv, FastAPI, Pydantic, ruff, pytest) · human
3. Python package with three entrypoints and make check · agent-ok · blocked by 1, 2
4. GitHub Actions CI: lint and tests · agent-ok · 3
5. Pure domain: quote verifier and stereo transcript merge · agent-ok · 3
6. Pure domain: MEDDICC rubric, score schema, rules scorer, proposal diff · agent-ok · 5
7. Audit M1 tools and get a free Gemini key · human
8. Postgres schema, repository, trace table and storage interface · agent-ok · 3, 7
9. RabbitMQ adapter with ack after commit and dead letters; Compose · agent-ok · 8
10. Golden call 1: scripted stereo call generated with say · agent-ok · 3
11. Transcribe stage and transcriber image · agent-ok · 5, 9, 10
12. Score stage: model interface, rules fallback, daily cap · agent-ok · 6, 9
13. Intake API, dry-run Slack payload, Compose end-to-end test · agent-ok · 11, 12
