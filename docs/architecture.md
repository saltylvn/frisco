# Frisco: system design and architecture

![One sales call in, one approved CRM update out](images/pipeline.svg)

How a sales call becomes an approved CRM update, what runs where, and why it is shaped this way. The full design is [`spec.md`](spec.md) (v0.4); the reasoning behind each choice is in [`decisions.md`](decisions.md).

**Status (2026-12-19):** M0 scaffold is done. M1 (walking skeleton in Docker Compose) is in progress. Each section below says what is **built**, **in review** (open PR) or **planned**.

## The shape in one line

A fixed workflow, not an agent: code runs every step in order, and the language model is used for exactly two things, scoring the call against MEDDICC and drafting next steps. Everything the model says is checked by code before a person sees it, and nothing reaches HubSpot until the deal owner approves.

## Pipeline

```mermaid
flowchart LR
    A[Stereo call + deal id] --> B[frisco-api<br/>intake]
    B -->|audio| V[(Shared volume)]
    B -->|call id| Q1[[transcribe queue]]
    Q1 --> T[Transcriber Job<br/>faster-whisper]
    T -->|transcript id| Q2[[score queue]]
    Q2 --> S[Scorer Job<br/>MEDDICC + verifier]
    S --> P[(Postgres<br/>proposal)]
    P --> SL[Slack: Approve / Edit / Reject]
    SL -->|approved| SC{Stale check}
    SC -->|deal unchanged| H[HubSpot write<br/>allow-listed fields]
    SC -->|deal changed| SL
    H --> R[Risk rules] --> DR[deal-risk channel]

    classDef ai fill:#A4F1CE,stroke:#5B0E31,color:#5B0E31
    classDef human fill:#5B0E31,stroke:#5B0E31,color:#A4F1CE
    classDef store fill:#799FF0,stroke:#5B0E31,color:#5B0E31
    class T,S ai
    class SL human
    class V,P,Q1,Q2 store
```

1. **Intake.** A stereo recording arrives with its HubSpot deal id. Audio goes to the shared volume, a row goes to Postgres, and only the call id goes on the queue.
2. **Transcribe.** One Kubernetes Job per call runs Whisper on each channel (left is the rep, right is the prospect) and merges the two by timestamp into a speaker-labelled transcript. Stereo channels give speaker labels without a diarization model.
3. **Score.** A Job scores the call letter by letter (Metrics, Economic buyer, Decision criteria, Decision process, Identify pain, Champion, Competition): an evidence quote, a 0 to 3 score and the gap, plus next steps and a suggested stage. The output must parse into a Pydantic schema.
4. **Verify.** Code checks that every quote appears verbatim in the transcript (case and whitespace tolerant). An invented quote falls back to the rules scorer or is marked "needs review".
5. **Propose.** The deal owner gets the proposed change in Slack as a diff (stage, next step, MEDDICC fields, with the quotes behind them) and can approve, edit or reject.
6. **Apply.** Only after approval, and only by the deal's owner. Frisco re-reads the deal first; if someone changed it since the proposal, it re-proposes instead of overwriting. Every write is logged with before and after values.
7. **Flag.** After each approval, rule-based checks (no economic buyer past a stage, no next-step date, champion gone quiet, score dropped) post at-risk deals to #deal-risk.

## Code layout: one package, two images

```mermaid
flowchart TB
    subgraph pkg[Python package frisco]
        E[entrypoints<br/>api · score · transcribe] --> D[domain<br/>pure functions, no I/O]
        E --> AD[adapters<br/>Postgres · RabbitMQ · storage · model · HubSpot · Slack]
    end
    pkg --> I1[image frisco<br/>api + scorer, slim]
    pkg --> I2[image frisco-transcriber<br/>adds faster-whisper]
```

- **Domain** (`src/frisco/domain`): the rules that matter, as pure functions you can test without a database or network. Rubric, quote verifier, risk rules, proposal diff, stale check, stereo merge.
- **Adapters** (`src/frisco/adapters`): thin wrappers around each outside system, so any one can be swapped (local volume for S3, Gemini for another model) without touching the pipeline.
- **Entrypoints** (`src/frisco/entrypoints`): wiring only. `frisco api`, `frisco score`, `frisco transcribe`.
- Whisper is heavy, so it lives in its own image; the API and scorer stay small.

## Running pieces

| Piece | Role | Status |
| --- | --- | --- |
| `frisco-api` (FastAPI) | intake, orchestration, state, HubSpot and Slack, approvals, risk rules; the only piece with internet access (plus the scorer's model call) | stub entrypoint built; M1 |
| Transcriber Job | one call id in, transcript out; faster-whisper on CPU, small int8 model | stereo merge built; stage in M1 |
| Scorer Job | one transcript id in, verified proposal out | quote verifier, rubric and rules scorer built |
| Postgres | source of truth: calls, transcripts, scores, proposals, approvals, trace | schema, repository and storage built |
| RabbitMQ | one queue per stage, each with a dead-letter queue | M1 |
| KEDA | scales Jobs on queue depth, from 0 to N | M3 |
| Prometheus + Grafana | queue depth, Jobs running, dead letters, latency, approval rate, tokens and cost | M3 to M4 |

## Reliability: how a call is never lost or doubled

- **Messages carry ids only.** Audio and transcripts stay in storage and Postgres; the queue never holds customer content.
- **Ack after commit.** A worker acknowledges a message only once its result is saved. If a Job dies mid-call, RabbitMQ redelivers it.
- **Every stage is idempotent.** A stage checks whether its output already exists, so a redelivered call finishes once.
- **Retries, then dead letters.** Three retries with backoff, then the message moves to a dead-letter queue that shows on the dashboard and can be replayed with one command.
- **Stale check before every write.** If a rep edited the deal after the proposal, Frisco re-proposes rather than overwrite their work.

## Kubernetes (M3 onward)

```mermaid
flowchart LR
    subgraph ns1[namespace frisco]
        API[frisco-api Deployment]
        TJ[transcriber ScaledJob]
        SJ[scorer ScaledJob]
    end
    subgraph ns2[namespace infra]
        RMQ[RabbitMQ]
        PG[Postgres]
        KEDA[KEDA]
    end
    subgraph ns3[namespace observability]
        PROM[Prometheus] --> GRAF[Grafana]
    end
    KEDA -.queue depth.-> RMQ
    KEDA -.0 to N.-> TJ
    KEDA -.0 to N.-> SJ
```

- k3d on the MacBook (M2 chip), kind in CI, one Helm chart for both. `make up` and `make down` on a fresh cluster.
- KEDA `ScaledJob`s watch RabbitMQ queue depth: zero workers when idle, up to `maxReplicaCount` (2 on the MacBook) under load. One Job per call.
- Requests and limits, probes, Secrets for keys, and a NetworkPolicy so only `frisco-api` and the scorer's model call reach the internet.
- Every third-party add-on (KEDA, RabbitMQ, Postgres, kube-prometheus-stack) is one pinned chart plus one values file in `deploy/addons/`, so a Terraform Helm provider can wrap the same files later.

## Guardrails

| Layer | What it does |
| --- | --- |
| Connectors | least privilege: HubSpot private app on a developer test account with deals read/write only; Slack bot can post and handle buttons only; model key mounted only into the scorer |
| Policy | dry-run by default; no CRM write without the deal owner's approval; only the approved diff, only allow-listed fields; idempotent writes keyed by call id |
| Untrusted input | the transcript is wrapped as data in the prompt, the model has no tools, and its only possible output is a schema-valid proposal; a golden call tests a prompt-injection attempt |
| Trace | every step (run, step, status, duration, tokens, error summary) in Postgres; transcript text never goes to logs |
| Cost | target $0 per call on a free model tier; daily cap on model calls and tokens pauses scoring; max 60 minutes of audio per call |

## How it is tested

1. **Domain:** pure Python tests for the verifier, stereo merge, rubric, risk rules, proposal diff and stale check. *Verifier and merge built.*
2. **Contract:** the model output schema rejects bad JSON, missing letters and invented quotes.
3. **Integration:** Testcontainers with real Postgres and RabbitMQ; a crash mid-step redelivers without duplicating.
4. **Cluster smoke in CI:** `make up` on kind, drop one call, see a proposal.
5. **Evals:** a golden set of scripted stereo calls (good, weak, at-risk, prompt injection, no deal id). Golden call 1 and its builder are built; the set grows to 15+ in M4 with pass bars (scores within ±1 on 80% of letters, 95% quote verification, the injection call never changes stage).

## What is built today

| Built and merged | Next |
| --- | --- |
| `frisco` package, three stub entrypoints, `make check` | RabbitMQ adapter and Compose |
| CI on GitHub Actions with uv | transcribe and score stages |
| Quote verifier and stereo transcript merge | intake API and dry-run Slack payload |
| Golden call 1: scripted stereo call builder and fixture | M1 end-to-end test in Compose |
| Postgres schema, repository, trace, storage | M2: HubSpot and Slack adapters, approval, stale check, risk rules |
| MEDDICC rubric, score schema, rules scorer, proposal diff | M2.5: `frisco report` and measured numbers |
| [Interactive demo site](https://frisco-demo-sigma.vercel.app) (simulated data) | |

## Deliberately left out

No multi-user UI, auth or billing. No live call joining. No autonomous CRM writes, ever, and no emails to prospects. No real customer audio. No diarization model, MinIO, Terraform or Argo CD in v1. Each is a door left open (storage interface, add-ons folder, model interface, rubric as config) rather than built now.
