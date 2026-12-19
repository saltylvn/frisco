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
