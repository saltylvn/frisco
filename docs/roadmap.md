# Roadmap

Each milestone is a set of small PRs that merge on their own. Done-checks are in `spec.md`.

| Milestone | Outcome | Status |
|---|---|---|
| M0 Scaffold | Python package with three entrypoints; CI lint + tests green | done |
| M1 Walking skeleton (Docker Compose) | one stereo call → transcript → schema-valid proposal → dry-run Slack message | in progress |
| M2 Kubernetes on the MacBook | `make up` on k3d; KEDA scales transcriber Jobs 0 → 2 → 0 | planned |
| M3 HubSpot + Slack for real | approve writes to the test account; reject writes nothing; stale deals re-proposed | planned |
| M4 Evals + trace | golden set 15+ meets pass bars in CI; cost and latency per call | planned |
| M5 Portfolio | README, diagram, demo video; optional Terraform wrapper | planned |
