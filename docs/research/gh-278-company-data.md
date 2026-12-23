# GH-278 Research: public company dataset and enrichment sources for account scoring

Status: findings, 2026-12-22 (two passes). Feeds GH-281 (loader) and GH-282 (enrichment). Company-level only (no people), $0, no accounts or keys. The repo is public, so no dataset is committed.

> **Market note.** The M3 design (`docs/design/m2.5-m3-proof-pack-and-account-scoring.md`) routes by US state, so it assumes US accounts. The only free source found with thousands of private food wholesalers is Companies House, which is **UK**. Choosing it would change the target market. That is a Commander decision; the recommendation below stays US.

## Recommendation

- **Dataset: SEC EDGAR bulk submissions** (`https://www.sec.gov/Archives/edgar/daily-index/bulkdata/submissions.zip`, refreshed nightly) plus `company_tickers_exchange.json`. A script fetches it and caches it outside the repo; only a tiny synthetic fixture is committed.
- **Enrichment (one source): Wikidata** (CC0), joined on the SEC CIK identifier.

### Limits, stated plainly

- EDGAR covers SEC filers only. SIC 5141 (Wholesale-Groceries, General Line) lists **67** filers, many of them shells or foreign issuers. The ticket's "a few thousand, including food and grocery wholesale" is **not met** by any free US source found.
- No free source for private US wholesalers was confirmed. OpenCorporates is paid; SAM.gov needs an account and key; Census gives counts only.
- Wikidata covers notable firms only, so small companies will miss enrichment fields.

## Comparison

| Source | Licence and terms | Company fields for the ICP | Access and limits | Account or key | Verdict |
|---|---|---|---|---|---|
| SEC EDGAR bulk | sec.gov information is public and may be copied or redistributed (privacy page) | Name, CIK, tickers and exchanges (confirmed). SIC and business address: key names not confirmed | data.sec.gov JSON, no key; fair access max 10 req/s; must declare a User-Agent; nightly ZIPs | None | **Recommended** |
| Wikidata | All structured data CC0 (Wikidata:Licensing) | Website (P856), CIK, HQ (P159), employees (P1128); property ids not checked live | Read API free; Wikimedia User-Agent policy; hCaptcha applies to edits only (we do not edit) | None for reads | **Recommended as the one enrichment** |
| OpenCorporates | Open data share-alike with attribution, or commercial | Name, status, address, SIC codes | Paid API from £2,250/yr; free only for public-benefit projects, by application | Yes | **Rejected** ($0 budget) |
| Companies House Free Company Data Product (UK) | Crown copyright per the FAQ; Open Government Licence not confirmed | Company number, name, registered address, status, incorporation date, SIC codes (confirmed in the FAQ) | Free download, no account or key. Monthly snapshot within 5 working days of month end; one ZIP of about 470 MB or 8 parts of about 49–70 MB | None | **UK only: option if the target market becomes UK** |
| GLEIF LEI | CC0 (GLEIF open data) | Legal name, jurisdiction, legal form, status, addresses. **No industry field** | Free API and files; covers LEI holders only (large, listed, regulated firms) | None | **Rejected** for industry filtering; useful only as an identifier join |
| SAM.gov entity extracts | Public extracts are FOIA-available | Entity records | Needs a personal SAM.gov account and API key; 10 requests/day without a federal role | Yes | **Rejected** (account and key) |
| US Census (CBP, SUSB) | Not re-checked | Firm counts by NAICS only, no company records | SUSB page returned 404; not verified | Unknown | Counts only; not a company-level source |

## Counting UK food wholesale (if chosen)

GH-281 would count rows in the Companies House CSV where status is Active and a SIC code is one of 46310, 46320, 46330, 46360, 46370, 46380 or 46390, with a script and a local cache outside the repo. **Unverified:** do not quote a number until that script has run.

## Unverified (check before GH-281 and GH-282)

- EDGAR submissions JSON key names for industry and address. The usual keys are `sic`, `sicDescription` and `addresses.business`, but no fetched SEC page confirmed them. GH-281 checks one real response before writing the loader.
- Wikidata property ids on a live entity.
- Companies House licence terms (Open Government Licence or Crown copyright terms).
- The Companies House count of active food and grocery wholesalers.
- Census SUSB counts.

## Sources (fetched 2026-12-22)

- SEC access policy and fair access: https://www.sec.gov/search-filings/edgar-search-assistance/accessing-edgar-data
- SEC APIs and bulk ZIPs: https://www.sec.gov/search-filings/edgar-application-programming-interfaces
- SEC website dissemination: https://www.sec.gov/privacy.htm
- SIC 5141 filer list: https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany&SIC=5141&type=10-K
- Wikidata licence: https://www.wikidata.org/wiki/Wikidata:Licensing
- Wikidata REST API: https://www.wikidata.org/wiki/Wikidata:REST_API
- OpenCorporates pricing: https://opencorporates.com/pricing/ and API: https://api.opencorporates.com/
- Companies House download page: https://download.companieshouse.gov.uk/en_output.html
- Companies House FAQ: https://resources.companieshouse.gov.uk/infoAndGuide/faq/publicDataProduct.shtml
- GLEIF open data: https://www.gleif.org/en/about/open-data
- SAM.gov entity extracts API: https://open.gsa.gov/api/sam-entity-extracts-api/

## Commander decision

**Decided 2026-12-22: US software, banks and healthcare, from SEC EDGAR.** This is option 1 with the food and grocery target replaced, because EDGAR lists only 67 general-line grocery wholesalers. The options as they were put:

1. **US, EDGAR public-company slice (recommended).** Small ICP, skewed to large firms; GH-281 to GH-284 can start.
2. **UK, Companies House.** Thousands of private wholesalers, but the target market and the state-based routing change.
3. **Hold** and run a follow-up spike for a free private US source. Delays GH-281 and GH-282.
