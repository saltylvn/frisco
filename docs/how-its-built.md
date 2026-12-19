# How Frisco is built: design first

![Design first, then build fast with guardrails](images/design-first.svg)

AI coding agents can write a working module in minutes, and in Frisco they do. That makes code cheap, and it moves the real engineering upstream: knowing what to build, what to leave out, how it fails, and what has to be true before anything merges. Frisco treats planning and design as the main work, and every artifact of that thinking lives in this repo where you can read it.

## 1. Start from the problem, not the stack

The design opens with who is hurting and why: reps update the CRM late or never, managers find slipping deals after they slip, and the tools that fix it are priced for enterprises. The skills to prove (queues, autoscaling, observability, AI evals) are listed next to it, and the rule is blunt: **every piece must serve the goal or the skills, or it waits.**

## 2. A spec that was cut before it was built

[`spec.md`](spec.md) was revised to v0.4 before a line of product code was written. v0.4 is the **lean cut**, approved on 2026-12-17, and most of its value is in what it removed:

| Cut | Replaced by | Saved |
| --- | --- | --- |
| Diarization model (pyannote/WhisperX) | stereo recordings, one channel per speaker | a model, a Hugging Face account, RAM |
| MinIO object store | a shared volume behind a `put`/`get` interface | a service; S3 stays one adapter away |
| Terraform now | Helm, with add-ons in `deploy/addons/` | a tool; Terraform can wrap the same values later |
| One image per service | one codebase, two images | code and CI time |
| LLM judge in v1 | verbatim quote check | cost; the check catches most bad output for free |

The spec also carries a **Not Doing** list (no autonomous CRM writes ever, no real customer audio, no multi-user UI) so scope creep has something to argue with.

## 3. Every decision written down, with the road not taken

[`decisions.md`](decisions.md) logs each choice with the option that lost and why. A few that shape everything:

- **Workflow, not an agent.** Fixed steps run by code; the model only scores and drafts. An agent choosing steps adds risk without adding value here.
- **Human approval before every CRM write.** Trust is the product for a sales leader, so this is never optional.
- **KEDA ScaledJob over an HPA.** True scale to zero and one Job per call.
- **RabbitMQ over Redis Streams, a Postgres queue or Kafka.** Dead letters and a KEDA scaler come built in.

## 4. Milestones with done-checks

[`roadmap.md`](roadmap.md) splits the build into M0 to M5. Each one is demoable on its own and ends with a check you can run, for example M2: *"10 calls scale transcriber Jobs 0 → 2 → 0 on Grafana; a killed Job's call is redelivered and finishes once."* No milestone is "done" because it feels done.

## 5. Built by AI agents through the Factory

Frisco's code is written by AI agents running in **the Factory**, Tyler's own agent system for building software. The Factory turns the plan into a production line with a human at every gate:

```mermaid
flowchart LR
    T[Ticket<br/>agent-ok, with a done-check] --> B[Builder agent<br/>branch + PR]
    B --> CI[CI<br/>lint, format, tests]
    CI --> S[Sentinel agent<br/>reviews the PR]
    S --> H[Tyler<br/>approves and merges]
    H --> M[(main)]

    classDef agent fill:#A4F1CE,stroke:#5B0E31,color:#5B0E31
    classDef human fill:#5B0E31,stroke:#5B0E31,color:#A4F1CE
    class B,S agent
    class H human
```

- **Tickets first.** The M0 and M1 design ([`design/m0-m1-walking-skeleton.md`](design/m0-m1-walking-skeleton.md)) breaks the work into 13 tickets, each marked **agent-ok** or **human** with its dependencies. Tool audits and API keys stay human; well-specified code goes to the agents.
- **A builder agent writes the code.** It picks up one ticket, opens one branch and one pull request, and follows the repo's rules (pure domain functions, tests first, no secrets). The package scaffold, the quote verifier, the stereo merge and the golden call were all opened by `factory-builder-agent`, and the Postgres layer and MEDDICC scoring are in review the same way.
- **A sentinel agent reviews it.** `factory-sentinel-agent` reviews each builder PR before a person looks at it.
- **CI gates it.** GitHub Actions runs `make check` (ruff lint, format check, pytest) on every PR.
- **A human merges it.** Agents never push to `main`. Tyler reads, approves and merges every PR.

The result is agent speed with engineering discipline: the agents do the typing, and the spec, the tickets and the gates decide what ships.

## 6. Six questions before any change

From [`build-methodology.md`](build-methodology.md), every piece of work answers these in its design note before it is built:

1. **Build or buy?** Use the official SDK or a mature package when one exists.
2. **Which layer?** Connector, guardrail, trace or thin entrypoint. If it fits none, question it.
3. **Is it on the Not Doing list?** Then stop.
4. **What does it write, and what guards that write?**
5. **What does the trace record, and what is redacted?**
6. **How does it fail?** Rate limit, timeout, partial data.

## Where it stands

M0 is done: package, entrypoints, CI, quote verifier, stereo merge and the first golden call are merged. M1 is in progress, with the Postgres layer and MEDDICC scoring in review. See [`architecture.md`](architecture.md#what-is-built-today) for the full built-versus-planned table.
