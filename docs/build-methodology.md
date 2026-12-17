# Frisco build methodology: product pragmatism

Saved 2026-11-23. Applies to everything built under Frisco. Source: Tyler's notes on building a CLI + MCP workflow tool with product pragmatism.

## What Frisco must be

- **Functional:** it works end to end and does a real job before it does a clever one.
- **Efficient to build:** work smart. Spend engineering hours only where they add value; reuse everything else.

## The core idea

Apply pragmatism to the project itself. The biggest trap in building a developer tool is turning a focused workflow runner into a giant platform. Keep scope tight with deliberate build-vs-buy choices.

## 1. Pragmatism rules

- **Don't build raw API clients from scratch.** Use official SDKs or mature open-source packages for GitHub, Slack, Postgres connections, schema validation and retries. Spend the hours on orchestration, guardrails and trace visibility.
- **Keep the CLI thin; keep orchestration explicit.** The CLI parses flags, loads config and invokes a clean workflow runner. No business logic, prompt strings or SQL inside command handlers.
- **Use a lightweight local store first.** For execution traces and run history, start with SQLite or structured JSONL log files. Put the trace sink behind an interface so it can be swapped later.
- **Keep a crisp "Not Doing" list.** State upfront what the tool will not do (for example: no multi-user web UI, no autonomous background daemon, no destructive production writes without explicit confirmation).

## 2. Architecture: three clean layers

The reference shape is a tool that gives developers and AI agents a safe, observable way to run multi-step workflows across tools like GitHub, Postgres and Slack. Example: a Release & Incident Triage Helper that checks recent PRs and commits, queries read-only Postgres metrics or error counts, posts a structured status summary to Slack, and records every step.

1. **Tool & MCP connector layer.** Wraps each external capability behind typed inputs and outputs and strict permission scopes (read-only database access vs write actions).
2. **Guardrail & policy layer.** Enforces rules before an action executes: block write/delete outside dry-run mode, validate the target environment (`staging` vs `prod`), require an interactive prompt before posting to a public channel or opening/merging a PR.
3. **Execution trace logger.** Records every step as a structured event: `run_id`, `step`, `tool_name`, `sanitized_args`, `status`, `duration_ms`, `error_summary`. Any failure or slow step can be inspected after the run.

## 3. Operational maturity over cleverness

- **Redaction and least privilege.** Secrets, connection strings and tokens stay out of trace logs and environment dumps.
- **Deterministic failure handling.** Defined behaviour when an external API rate-limits, times out or returns partial data: clean exit codes for CI and scripts, human-readable diagnostics for terminal users.
- **One-command local setup.** A clear `README.md` with setup steps, example commands, sample trace output, and a short section on why specific libraries were chosen and others skipped.

## How to apply this on every piece of work

Before building anything in Frisco, answer these in the design note:

1. **Build or buy?** Is there an official SDK or mature package for this? If yes, use it and say which.
2. **Which layer?** Connector, guardrail, trace, or thin entry point (CLI/MCP). If it doesn't fit one, question it.
3. **Is it on the Not Doing list?** If so, stop.
4. **What does it write, and what guards that write?** Dry-run default, environment check, confirmation.
5. **What does the trace record, and what is redacted?**
6. **How does it fail?** Rate limit, timeout, partial data: exit code and message.

## Open decisions (settle in the first design note)

- **What Frisco is.** These notes describe a CLI + MCP workflow tool; confirm the exact job it does and for whom.
- **Storage.** This methodology says local store first (SQLite or JSONL). A Neon Postgres project named `frisco` is already linked. Decide whether Neon is the trace sink from day one, a later swap behind the interface, or only the read-only database the tool queries.
- **Not Doing list.** Write the real one for Frisco in `docs/spec.md`.
