"""Company fields from the Wikidata Query Service, matched on the SEC CIK only (P5531).

Fetched text is untrusted: only allow-listed fields are kept, and nothing fetched is logged.

Query limits, quoted from
https://www.mediawiki.org/wiki/Wikidata_Query_Service/User_Manual ("Query limits"):
  "One client (user agent + IP) is allowed 60 seconds of processing time each 60 seconds"
  "One client is allowed 30 error queries per minute"
  "Clients exceeding the limits above are throttled with HTTP code 429. Use Retry-After
  header to see when the request can be repeated."
  "access to the service is limited to 5 parallel queries per IP"
The query runtime limit is 60 seconds. So calls are sequential and MIN_INTERVAL_SECONDS
apart, which is at most 30 a minute even if every one fails. The limit is per instance.
"""

import http.client
import logging
import re
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Mapping
from datetime import UTC, datetime

from pydantic import BaseModel, ValidationError

from frisco.domain.enrichment import COMPANY_FIELDS, CompanyRef, EnrichedField, EnrichmentResult
from frisco.domain.icp import FieldValue

log = logging.getLogger(__name__)

ENDPOINT = "https://query.wikidata.org/sparql"  # fixed: https, one host
USER_AGENT_ENV = "FRISCO_ENRICHMENT_USER_AGENT"
TIMEOUT_SECONDS = 30
MAX_BYTES = 1_000_000
MIN_INTERVAL_SECONDS = 2
MAX_ATTEMPTS = 3
MAX_RETRY_AFTER_SECONDS = 120

# P856 website, P159 headquarters, P1128 employees: not checked against live Wikidata.
_QUERY = """SELECT DISTINCT ?item ?field ?value WHERE {{
  VALUES ?cik {{ {ciks} }}
  ?item wdt:P5531 ?cik .
  OPTIONAL {{
    {{ ?item wdt:P856 ?value . BIND("website" AS ?field) }}
    UNION {{ ?item wdt:P1128 ?value . BIND("employee_count" AS ?field) }}
    UNION {{ ?item wdt:P159 ?place . ?place rdfs:label ?value .
             FILTER(LANG(?value) = "en") BIND("headquarters" AS ?field) }}
  }}
}}"""


class _Term(BaseModel):
    type: str
    value: str


class _Response(BaseModel):
    """application/sparql-results+json."""

    head: dict[str, list[str]]
    results: dict[str, list[dict[str, _Term]]]


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise urllib.error.HTTPError(req.full_url, code, "redirect refused", headers, fp)


def build_opener(*handlers: urllib.request.BaseHandler) -> urllib.request.OpenerDirector:
    return urllib.request.build_opener(_NoRedirect, *handlers)


def _clean(name: str, term: _Term) -> FieldValue | None:
    text = term.value
    if name == "employee_count":
        return int(text) if re.fullmatch(r"\+?[0-9]{1,9}", text) else None
    if not text.strip() or not text.isprintable():
        return None
    if name == "website":
        ok = term.type == "uri" and len(text) <= 2048 and text.startswith(("https://", "http://"))
        return text if ok else None
    return text if len(text) <= 200 else None


class WikidataEnrichment:
    """An EnrichmentPort over Wikidata. Without a User-Agent setting it makes no call."""

    source = "wikidata"

    def __init__(
        self,
        env: Mapping[str, str],
        opener: urllib.request.OpenerDirector | None = None,
        now: Callable[[], datetime] = lambda: datetime.now(UTC),
        clock: Callable[[], float] = time.monotonic,
        sleep: Callable[[float], None] = time.sleep,
    ) -> None:
        self._agent = env.get(USER_AGENT_ENV, "").strip()
        self._opener = opener or build_opener()
        self._now, self._clock, self._sleep = now, clock, sleep
        self._not_before = float("-inf")
        self._lock = threading.Lock()  # one call at a time

    def enrich(self, ref: CompanyRef) -> EnrichmentResult:
        values: dict[str, FieldValue] = {}
        reasons: dict[str, str] = {}
        answer = self._ask(ref.cik)
        failure = answer if isinstance(answer, str) else None
        if not failure:
            found: dict[str, dict[str, _Term]] = {}
            for row in answer:
                if "field" in row and "value" in row:
                    found.setdefault(row["field"].value, {})[row["value"].value] = row["value"]
            for name in COMPANY_FIELDS & found.keys():
                if len(found[name]) > 1:
                    reasons[name] = "ambiguous"
                    continue
                value = _clean(name, *found[name].values())
                if value is None:
                    reasons[name] = "invalid_value"
                else:
                    values[name] = value
        log.info("company %s source %s: %s", ref.company_id, self.source, failure or "ok")
        at = self._now()
        fields = [
            EnrichedField(
                name=name,
                value=values.get(name),
                source=self.source,
                fetched_at=at,
                reason=None if name in values else failure or reasons.get(name, "not_found"),
            )
            for name in sorted(COMPANY_FIELDS)
        ]
        return EnrichmentResult(company_id=ref.company_id, source=self.source, fields=fields)

    def _ask(self, cik: str) -> list[dict[str, _Term]] | str:
        """The rows of the one matching item, or a reason code."""
        if not self._agent or not self._agent.isprintable():
            return "user_agent_missing"
        forms = dict.fromkeys([cik.zfill(10), cik.lstrip("0") or "0"])
        query = _QUERY.format(ciks=" ".join(f'"{form}"' for form in forms))
        request = urllib.request.Request(
            f"{ENDPOINT}?{urllib.parse.urlencode({'query': query})}",
            headers={"User-Agent": self._agent, "Accept": "application/sparql-results+json"},
        )
        with self._lock:
            body = self._fetch(request)
        if isinstance(body, str):
            return body
        if len(body) > MAX_BYTES:
            return "response_too_large"
        try:
            parsed = _Response.model_validate_json(body)
        except ValidationError:
            return "malformed_response"
        rows = parsed.results.get("bindings")
        if (
            rows is None
            or "item" not in parsed.head.get("vars", [])
            or any("item" not in row for row in rows)
        ):
            return "malformed_response"
        items = {row["item"].value for row in rows}
        if len(items) != 1:
            return "ambiguous" if items else "not_found"
        return rows

    def _fetch(self, request: urllib.request.Request) -> bytes | str:
        """The body (at most MAX_BYTES + 1), or a reason code. Retries 429, 5xx and timeouts."""
        reason = "source_unavailable"
        for attempt in range(MAX_ATTEMPTS):
            wait = self._not_before - self._clock()
            if wait > 0:
                self._sleep(wait)
            self._not_before = self._clock() + MIN_INTERVAL_SECONDS
            asked = 0
            try:
                with self._opener.open(request, timeout=TIMEOUT_SECONDS) as response:
                    return response.read(MAX_BYTES + 1)
            except urllib.error.HTTPError as error:
                if error.code != 429 and error.code < 500:
                    return "source_unavailable"
                reason = "rate_limited" if error.code == 429 else "source_unavailable"
                header = error.headers.get("Retry-After", "")
                if re.fullmatch(r"[0-9]{1,9}", header):
                    asked = min(int(header), MAX_RETRY_AFTER_SECONDS)
            except (OSError, http.client.HTTPException, ValueError) as error:
                cause = error.reason if isinstance(error, urllib.error.URLError) else error
                if not isinstance(cause, TimeoutError):
                    return "source_unavailable"
                reason = "source_unavailable"
            backoff = MIN_INTERVAL_SECONDS * 2**attempt
            self._not_before = max(self._not_before, self._clock() + max(backoff, asked))
        return reason
