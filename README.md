# Frisco

Drop sales calls in; Kubernetes scales from 0 to N workers; each rep gets a MEDDICC-scored CRM update in Slack to approve; nothing touches HubSpot without a human yes.

Live demo: [frisco-demo-sigma.vercel.app](https://frisco-demo-sigma.vercel.app), an interactive walkthrough of one scripted call (simulated data; source in `site/`).

Status: M0 scaffold. Design: [`docs/spec.md`](docs/spec.md). Example commands and sample trace output land with M1.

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
