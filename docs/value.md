# Why Frisco: what it changes for a sales team

![What changes for a sales team](images/before-after.svg)

Every sales team already has the truth about its pipeline. It is said out loud on calls every day, and then it evaporates. Frisco captures it: each call becomes a MEDDICC-scored CRM update the rep approves in one tap, every value carries the buyer's own words, checked word for word against the call, and every at-risk deal gets flagged while there is still time to save it.

HubSpot's own AI can now draft deal updates from transcripts (the Deal Progression beta on Sales Hub Professional), but it does not show where each value came from. Frisco is the proof layer next to it: a forecast leaders can check, handoffs that carry what was promised, a competitor radar in buyers' words, and coaching from real quotes. It brings what used to need an enterprise contract to a 10 to 40 rep team on HubSpot: the parts of Gong most mid-size teams actually use (call-to-CRM updates, deal risk and forecast inspection, competitor insights, coaching from real calls, briefs and handoffs) at a fraction of the cost. It does not try to match Gong's benchmark data, live call coaching or analytics suite.

How it works is in [`architecture.md`](architecture.md).

> **Status (2026-12-19):** Frisco is a build in progress. M0 is done and M1 (one call end to end in Docker Compose) is underway. The outcomes below are what the design delivers by construction; the first measured numbers (call-to-CRM time, approval rate, quote accuracy, cost per call) land with the M2.5 Proof pack, and the full eval set with M7.

## The problem every growing sales team has

- **The CRM is late, partial or empty.** Reps update deals days later, from memory, if at all. The forecast is built on that.
- **Deals die quietly.** Nobody notices there is no economic buyer, no next step or a champion gone silent until the deal is lost.
- **MEDDICC lives in reps' heads.** The team agreed on a method; nobody can see, deal by deal, which letters are actually covered.
- **The fix is priced out of reach.** Small and mid-size teams get spreadsheets on one side and enterprise-priced call-intelligence contracts on the other, with nothing in between.

## What Frisco changes

| For | The change |
| --- | --- |
| **Reps** | The CRM update writes itself. Minutes after the call, the stage, next step and MEDDICC fields are drafted, each with the quote it came from. Approve, edit or reject in Slack, where they already live. No more Friday-afternoon data entry. |
| **Sales managers** | Every call is scored against the same rubric, so coaching starts from evidence ("no economic buyer named in three calls") instead of gut feel. At-risk deals land in #deal-risk before they slip, not after. |
| **RevOps** | Clean, consistent deal data without chasing anyone. Writes touch only allow-listed fields, every change is logged with before and after values, and a rep's own edit is never overwritten. |
| **Leadership** | A forecast built on what buyers actually said, updated the day they said it, and a commit check before the forecast call that names the deals with nothing behind them. |
| **SDRs, AEs and CS** | Handoff briefs with the pain, the people and what was promised, in the buyer's words, so nobody re-runs discovery and CS starts with the promises (planned, M2.6). |
| **Marketing and product** | A competitor and objection radar from every call, with win rate when a competitor is named (planned, M2.6). |

## Built for trust, because sales leaders won't adopt anything else

- **A human approves every CRM write.** Frisco proposes, the deal owner decides. No autonomous writes and no emails to prospects, ever.
- **Zero invented evidence.** Every quote the model cites is checked word for word against the transcript. If it isn't there, the claim is dropped or flagged for review.
- **Dry-run by default.** A team can watch proposals for weeks before switching writes on.
- **Prompt injection can't move a deal.** The transcript is treated as data, the model has no tools, and its only possible output is a structured proposal. A dedicated test call attempts an injection and must never change a deal's stage.
- **Your methodology, not ours.** MEDDICC is the default and lives in config, so BANT or SPICED is a file change.

## Costs almost nothing to run

- **$0 target per call** on a free model tier, with a daily cap so a busy week can't run up a bill.
- **Scales to zero.** Nothing runs between calls. Drop in 20 calls and Kubernetes spins up workers in parallel, then scales back to zero.
- **Runs anywhere.** A laptop today, any Kubernetes cluster tomorrow, from the same Helm chart.

## What it proves about the engineering behind it

Frisco turns how deals are actually run (MEDDICC, stage hygiene, at-risk rules) into a reliable system that connects call audio, a language model, Slack and HubSpot. That is GTM engineering: revenue process knowledge and production automation in one build. Under the hood it exercises Docker, Kubernetes, KEDA autoscaling, RabbitMQ with retries and dead letters, Helm, Prometheus and Grafana, and AI evals with a golden set in CI. It was designed before it was built, and built by AI agents in Tyler's Factory under human review: see [`how-its-built.md`](how-its-built.md).

## Out of scope, on purpose

One sales team and one HubSpot account; recordings, not live calls; scripted demo calls only, never real customer audio. The full list is under "Not Doing" in [`spec.md`](spec.md).
