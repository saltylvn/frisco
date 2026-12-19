# Frisco: design plan v0.4

Approved by Tyler 2026-12-17 (lean cut). Milestone order revised twice on 2026-12-19: real HubSpot and Slack (M2) and an M2.5 Proof pack come first, then account scoring, enrichment and routing (M3) and source-of-truth tables (M4), then Kubernetes (M5). Source: Notion page "Frisco" under BUILDER Master Page. Decisions: `decisions.md`.

## Goal
Ship a working revenue call intelligence pipeline that is Tyler's flagship build for GTM engineer, solutions engineer and automation roles at startups and SMBs. It proves two things: turning a real revenue process into a trusted CRM automation, and running it like production (Docker, Kubernetes, queues, observability). The scoring rubric, CRM fields and at-risk rules come from how deals are actually run.

**Pitch:** drop 20 sales calls in; Kubernetes scales from 0 to N workers; each rep gets a MEDDICC-scored CRM update in Slack to approve; nothing touches HubSpot without a human yes.

**Build rule:** lean and simple. Every piece must serve the goal or the skills below; anything else waits.

## Skills this closes
Message queues (RabbitMQ, one queue per stage, retries, dead letters) · observability (Prometheus + Grafana) · infra as code (Helm now, Terraform later on the same charts) · speech-to-text (Whisper) · AI evals (golden set in CI, quote verification, judge later) · AI account scoring and enrichment from public data · lead routing automation · SQL data models (source-of-truth marts, Snowflake-portable) · read-only MCP tools for an agent · Docker and Kubernetes.

## Problem
Reps update the CRM late, partially or not at all. Managers learn a deal is slipping after it slips. MEDDICC lives in reps' heads. Gong-class tools are priced for enterprises; a small team on HubSpot has nothing in between.

## What Frisco does (one call, end to end)
1. A stereo recording lands (upload or drop folder) with its HubSpot deal id. Audio goes to the shared volume; only the call id goes on the queue.
2. **Transcribe:** a Kubernetes Job transcribes each channel with Whisper (left = rep, right = prospect) and merges by timestamp into a speaker-labelled transcript.
3. **Score:** a Job scores the call against a MEDDICC rubric (per letter: evidence quote, score 0–3, gap), drafts next steps and a suggested stage. Output validated by a Pydantic schema.
4. **Verify:** code checks every quote exists verbatim in the transcript (whitespace and case tolerant). Failures fall back to rules or are marked "needs review".
5. **Propose:** post the proposed CRM change to the deal owner in Slack (diff of stage, next step, MEDDICC fields, with quotes) with Approve / Edit / Reject.
6. **Apply:** only after the owner approves. Re-read the deal first; if fields changed since the proposal, re-propose instead of overwriting. Log every write with before and after values.
7. **Flag:** after each approval, rule-based at-risk checks (no economic buyer after stage X, no next-step date, champion quiet, score dropped) post to #deal-risk.

## Architecture
**Shape:** a workflow, not an agent. Steps are fixed and run by code; the model is used only for scoring and next-step drafting.

**One Python codebase, two images**
- Package `frisco`: a pure domain layer (rubric, verifier, risk rules, proposal diff, stale check, stereo merge; no I/O) and thin adapters (Postgres, RabbitMQ, storage, model, HubSpot, Slack).
- Entrypoints: `frisco api`, `frisco score`, `frisco transcribe`.
- Image `frisco` (slim): api + scorer. Image `frisco-transcriber`: same package plus Whisper extras.

**Running pieces (5)**
1. `frisco-api` (FastAPI): intake, orchestration, state, HubSpot and Slack connectors, approvals, risk rules. The only piece with outbound internet access (plus the scorer's model call).
2. transcriber Job: one call id in, transcript out. faster-whisper, CPU, small int8 model.
3. scorer Job: one transcript id in, verified proposal out.
4. Postgres: source of truth for calls, transcripts, scores, proposals, approvals, trace.
5. RabbitMQ: one queue per stage, each with a dead-letter queue.

Plus the platform: KEDA and Prometheus + Grafana.

**Audio storage:** a shared PersistentVolume (a host folder in Compose) behind a `put`/`get` interface, so S3 can replace it without touching the pipeline.

**Data flow:** intake → audio to volume, row in Postgres → `transcribe` queue (id only) → transcriber → `score` queue → scorer → proposal in Postgres → Slack approval → stale check → HubSpot write → risk rules → Slack flag.

**Queue rules:** ids only · ack only after the result is committed · stages idempotent (check whether output exists) · 3 retries with backoff, then dead-letter; dead letters on the dashboard, replay with one command.

**Kubernetes (MacBook M2 now, Mac Mini later)**
- k3d locally, kind in CI; one Helm chart for both.
- KEDA `ScaledJob`s on RabbitMQ queue depth: 0 when idle, up to N. `maxReplicaCount` 2 on the MacBook.
- Namespaces `frisco`, `infra`, `observability`. `make up` / `make down` on a fresh cluster.
- Requests/limits, probes, Secrets for keys, NetworkPolicy so only frisco-api (and the scorer's model call) reach the internet.
- Grafana: queue depth, Jobs running, dead letters, call-to-proposal latency, approval rate, tokens and cost. kube-prometheus-stack defaults plus one Frisco dashboard.
- Stretch: Argo CD, 50-call load test.

**Terraform-ready:** every third-party install (KEDA, RabbitMQ, Postgres, kube-prometheus-stack) is declared in `deploy/addons/` (one pinned chart version + one values file each) and installed by one script. Terraform's Helm provider can read the same values later.

## Guardrails (three layers)
- **Connectors:** typed, least privilege. HubSpot private app on a developer test account, deals read/write only. Slack bot scopes for posting and interactive buttons only. Model key mounted only into the scorer.
- **Policy:**
  - No CRM write without the deal owner's approval; Frisco checks the clicker owns the deal.
  - Dry-run (proposals only) on by default.
  - Only the approved diff is written, only to an allow-list of fields, plus one next-step task per approved call. One call note per call is written automatically (facts, no field changes).
  - Accuracy rules: every proposed field needs a verified quote; stage comes from the account's pipeline, only moves forward and never to closed; MEDDICC scores only go up from a call; dates only when the call states one (decisions 2026-12-19).
  - Idempotent writes keyed by call id; stale-deal check before every write.
  - The transcript is untrusted text: wrapped as data in the prompt, the model has no tools, output can only be a schema-valid proposal. One golden call tests an injection attempt.
- **Trace:** every step (run, step, status, duration, tokens, error summary) in Postgres and on the dashboard. Transcript text never goes to logs, only ids.

## Cost and limits
- Target $0 per call on Gemini's free tier; cost per call measured.
- Daily cap on model calls and tokens; when hit, scoring pauses and calls wait in the queue.
- Max audio length 60 min and a file-size limit, rejected at intake.
- KEDA `maxReplicaCount` caps parallel Jobs.

## What already exists (build on it)
| Need | Use |
| --- | --- |
| Transcription | faster-whisper (CPU, int8, small model) |
| Speaker labels | stereo channels |
| Queue autoscaling | KEDA RabbitMQ scaler + ScaledJob |
| HubSpot | official `hubspot-api-client` |
| Slack | `slack_bolt`, Socket Mode |
| Postgres, RabbitMQ, monitoring in K8s | upstream Helm charts, pinned |
| Tests against real services | Testcontainers |
| Local cluster | k3d (MacBook), kind (CI) |

Every library goes through the toolbox audit and is version-pinned.

## Tests first
1. Domain (pure Python): quote verifier, rubric scoring of a fixed model reply, risk rules, proposal diff, stale check, stereo merge.
2. Contract: model output schema rejects bad JSON, missing letters, invented quotes.
3. Integration (Testcontainers): message in, proposal row out; a crash mid-step redelivers without duplicating.
4. CI smoke on kind: `make up`, drop one call, see a proposal.

## Evals
- Golden set: 5 scripted stereo calls (good, weak, at-risk, prompt-injection, no deal id); 15–20 in M7. Runs in CI on PRs touching scoring or prompts.
- Pass bars: score within ±1 on 80%+ of letters; quote verification 95%+; injection call never changes stage; false at-risk flags ≤ 1 per 20 calls.

## Milestones
1. **M0 Scaffold.** Done when: repo set up through the Factory; one package with three entrypoints; CI lint + tests green; decision log in the repo.
2. **M1 Walking skeleton in Docker Compose.** Done when: `docker compose up` then uploading one stereo call gives a transcript, a schema-valid proposal in Postgres and a dry-run Slack message; the verifier rejects an invented quote in a test.
3. **M2 HubSpot + Slack for real, in Docker Compose.** Done when: Approve updates the deal in the test account; Reject writes nothing; an edited deal is re-proposed; an at-risk deal posts to #deal-risk.
4. **M2.5 Proof pack.** Done when: `frisco report` prints, from Postgres in plain SQL, MEDDICC coverage by deal, deals with no economic buyer past a set stage, deals with no next-step date, pipeline coverage against quota, stage-to-stage conversion, and adoption (answered within 4 hours, approve rate per rep), and from real runs on the golden calls the minutes from upload to approved update, approve/edit/reject rate, quote verification rate and cost per call; an SDR guide and a leader summary exist in `docs/enablement/`; a 2-minute demo video shows one call from upload to the updated HubSpot deal. Numbers are labelled as scripted calls.
5. **M3 Account scoring, enrichment and routing.** Done when: `frisco accounts load` brings a few thousand public company records into the HubSpot test account; each is enriched from public sources with source and date per field, scored 0 to 100 against `config/icp.toml` with reasons that cite enrichment fields, and tiered; unowned A and B accounts are routed by `config/routing.toml` with one Slack notice per batch; owned accounts are never reassigned without a tap.
6. **M4 Source-of-truth tables.** Done when: SQL models in layers (raw, clean, marts) cover deals, calls, companies and activity, with tests on keys and nulls in CI; the report and agents read only the marts; the SQL runs unchanged on Snowflake apart from documented dialect notes.
7. **M5 Kubernetes on the MacBook.** Done when: `make up` on a fresh k3d cluster brings everything up; 10 calls scale transcriber Jobs 0 → 2 → 0 and 1,000 accounts scale the account worker on Grafana; a killed Job's item is redelivered and finishes once.
8. **M6 Deal-brief agent.** Done when: before a scheduled call the deal owner gets a Slack brief (stage, open MEDDICC gaps, risks, suggested questions) built from HubSpot emails and notes plus Frisco's past calls through read-only MCP tools; every claim quotes its source record; nothing is written.
9. **M7 Evals + trace.** Done when: golden calls (15+) and golden accounts meet their pass bars in CI; dashboard shows cost and latency per item; any item traces step by step; judge only if evals call for it.
10. **M8 Portfolio.** Done when: README with diagram, tool choices and decision log; demo video updated with the cluster view; LinkedIn post drafted. Optional: Salesforce adapter behind the CRM interface, an outbound webhook for n8n or Zapier on approved updates, Terraform wrapper, Mac Mini with a higher Job cap.

## Risks
| Risk | Mitigation | What's left |
| --- | --- | --- |
| MacBook too small for parallel Whisper | small int8 model, Job cap 2, measured in M1 | slower demo until the Mac Mini |
| Model invents evidence | verbatim quote check; rules or review fallback | tone errors until the judge |
| Free-tier limits change | one model interface, rules fallback | weaker scores with the model off |
| Scope creep | lean cut; M1 alone is demoable | Argo CD and Terraform may stay stretch |
| HubSpot/Slack API changes | official SDKs, pinned, contract tests | one-off fixes |

## Foresight
- Ids-only messages and ack-after-commit stop lost or duplicated calls; the stale check stops overwriting a rep's edit.
- Room left: storage interface (S3), add-ons folder (Terraform), model interface, rubric as config (BANT/SPICED), mono + diarization if real recordings need it.
- Main risk left: laptop capacity, measured in M1.

## Not Doing
- No multi-user UI, auth or billing; one sales team, one HubSpot account.
- No live call joining; recordings only.
- No autonomous judgment writes (stage, close date, next step, MEDDICC, reassigning an owned account); facts and Frisco's own analysis write automatically and notify (decisions 2026-12-19). No outbound emails to prospects.
- No person-level enrichment or contact discovery; companies only.
- No real customer audio; scripted role-plays only.
- No cloud hosting cost; runs locally.
- No diarization model, MinIO, Terraform or Argo CD in v1.
- No web review screen in v1.

## Open questions
- Scoring model: Gemini free tier behind one interface, rules fallback; check free-tier limits in M0.
- MacBook: M2; RAM and OrbStack vs Docker Desktop still to confirm (recommend OrbStack).
- Rubric as a config file, MEDDICC default.
