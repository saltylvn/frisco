# Spike: a HubSpot app card on the deal record

Ticket GH-287 (saltylvn/factory). Research date: 2026-12-21. Docs only; no HubSpot app or account was created.

## Question

Can Frisco show each field's verified quote and time inside the HubSpot deal record, and what does it cost?

## Answer

Feasible on paper, not proven. Three things are unconfirmed (see Open questions), so the recommendation is to wait.

## Findings

### Where a card can sit

- A card in the deal middle column uses `crm.record.tab`; the sidebar uses `crm.record.sidebar`. Both take `objectTypes` including `DEALS`.
- Source: HubSpot developer docs, app cards overview and reference (read via Context7, `/websites/developers_hubspot`, 2026-12-21).

### App types and install limits

- A static-token private app installs into one standard account, plus up to 10 test accounts. No marketplace review.
- An OAuth private app allows 10 allowlisted accounts.
- A single-account private install does not need marketplace review. Marketplace listing applies to public apps only.
- Source: "manage apps in HubSpot" (installation limits) and app configuration (distribution, auth), Context7, 2026-12-21.

### Fetching from Frisco (`hubspot.fetch`)

- The card calls Frisco with `hubspot.fetch()`, only to HTTPS URLs listed in `permittedUrls`. Localhost is not allowed.
- So Frisco's API (`frisco api`) needs a public HTTPS endpoint. This is the main cost: hosting, TLS, and auth on a public surface.
- Auth: `hubspot.fetch` can send the app's signed request; Frisco would verify it. Details were not retrieved; check before building.
- An app with Sensitive Data scopes cannot use `hubspot.fetch()`. The card must not request those scopes, so deal fields shown must not be Sensitive Data.
- Source: UI extensions overview and fetching data, Context7, 2026-12-21.

### Development account

- A free developer test account fits for development. It is free and has a 90-day enterprise-feature trial. The CLI `create-test-account` defaults hubs to ENTERPRISE.
- Source: developer MCP tools and account types, Context7, 2026-12-21. The account-types text was truncated, so the full limits list is unread.

## Open questions

1. Does an app card need a paid HubSpot tier on a standard (non-test) account? Not confirmed. This decides whether small clients can use it, and Frisco targets small companies.
2. What are the full test-account limits, and what happens after the 90-day trial ends?
3. How `hubspot.fetch` authenticates to a third-party API (signature check) in practice.

All sources came from the docs index, not live pages, so confirm each on developers.hubspot.com before building.

## Recommendation

Keep evidence in the HubSpot call note and Slack for now. Do not build the card yet.

- The note and Slack already carry the quote and time with no new infrastructure.
- The card needs a public HTTPS endpoint for a service that is local and dry-run by default.
- Open question 1 could rule out the small clients Frisco is for.

Revisit when a client asks for in-record evidence, after a time-boxed check (about 1 hour) in a free developer test account that answers open questions 1 to 3.

## Ticket text for the build (if the check passes)

**Title:** Build a HubSpot app card on the deal record showing field evidence

**Goal:** Show each field's verified quote and time on the deal record.

**Acceptance criteria:**
- Card at `crm.record.sidebar` (or `crm.record.tab`) for `DEALS`, in a free developer test account only.
- Card fetches from a public HTTPS Frisco endpoint listed in `permittedUrls`; the endpoint verifies HubSpot's request signature.
- Shows quotes and times only, never transcript text; no Sensitive Data scopes.
- Dry-run stays the default; no secrets in the repo or logs; tests mock HubSpot.

**Blocked by:** the test-account check above.
