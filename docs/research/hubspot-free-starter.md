# Spike: what HubSpot Free and Starter allow for Frisco

Ticket GH-300 (saltylvn/factory). Research date: 2026-12-21. Docs only; no HubSpot account or app was created.

## Question

Which Frisco features work on HubSpot Free and Starter, and how does each degrade?

## Answer

The M2.7 small-team build works on Free and Starter, with two real gates:

- Free has no custom pipelines and a 1,000-contact cap.
- The forecast tool is Professional and above, so the commit check must use stage plus close date.

Three items are unconfirmed (see Open questions). Confirm them before GH-301.

## Findings

### Private app scopes (deals, notes, tasks, contacts)

- Private apps reach deals, contacts and schemas on all tiers. Frisco's read and write on these works on Free and Starter.
- Sensitive Data scopes are Enterprise only. Frisco must not request them.
- Not confirmed: the exact scope names for notes and tasks. The scopes page was read as a search excerpt only.
- Sources: HubSpot developer docs, scopes list, https://developers.hubspot.com/docs/apps/developer-platform/build-apps/authentication/scopes (search excerpt, 2026-12-21); technical limits (below).

### Custom deal properties

- The per-object custom property limit for Free and Starter was not found. Do not assume a number.

### Forecast categories

- The forecast tool and its categories are Professional and above. Whether the deal forecast category property is editable on Starter is not confirmed.
- Source: HubSpot Knowledge, forecast tool, https://knowledge.hubspot.com/forecast/use-the-forecast-tool (Context7 `/websites/knowledge_hubspot`, 2026-12-21).

### Pipelines, contacts and associations

| Limit | Free | Starter |
|---|---|---|
| Custom pipelines | 0 (default only) | 15 |
| Contacts | 1,000 cap | not capped by this limit |
| Associations per record | 10,000 | 250,000 |

- Sources: HubSpot Products & Services Catalog, Technical Limits, https://legal.hubspot.com/hubspot-product-and-services-catalog/technical-limits (scraped 2026-12-21); custom pipelines by tier, https://knowledge.hubspot.com/object-settings/set-up-and-customize-pipelines (Context7, 2026-12-21).

### API rate limits

- Private apps on Free and Starter: 100 calls per 10 seconds per app, and 250,000 calls a day per account.
- Capacity packs are paid, so they are out ($0 budget).
- Source: HubSpot developer docs, usage guidelines (private app limits table), Context7 `/websites/developers_hubspot`, 2026-12-21.

## Frisco features

| Feature | Free | Starter | Fallback |
|---|---|---|---|
| Private app read/write on deals, contacts, schemas | works | works | none needed |
| Call note (engagement write) | works (expected) | works (expected) | notes scope name unconfirmed |
| Field writes | works | works | none needed |
| MEDDICC as custom deal properties | degrades | degrades | property limit unconfirmed; keep MEDDICC in Postgres and the call note |
| Commit check (forecast category) | degrades | degrades | use stage plus close date |
| Nudge (deal search) | works, default pipeline only | works, up to 15 pipelines | none needed |
| Contacts above 1,000 | unavailable | n/a | adapter detects the tier and stops with a message |

Rules for the adapter:

- Back off on HTTP 429.
- Make writes idempotent, so a retry never duplicates a note or field.
- Never request Sensitive Data scopes.

## Open questions

Confirm before GH-301:

1. Custom property count limit on a Free and a Starter test account.
2. Scope names for notes and tasks.
3. Whether the forecast category is editable on Starter.

All sources came from the docs index or search excerpts, not live pages. Confirm each on developers.hubspot.com and knowledge.hubspot.com before building.

## Recommendation

Build GH-301 for Free and Starter with the fallbacks above. Do not depend on the forecast tool or on custom MEDDICC properties until open questions 1 and 3 are answered.
