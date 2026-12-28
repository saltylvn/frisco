"""The Wikidata adapter. Every response is hand-built, not recorded. No sockets."""

import io
import json
import logging
import urllib.error
import urllib.parse
import urllib.request
import urllib.response
from email.message import Message

import pytest

from frisco.adapters.enrichment import EnrichmentPort
from frisco.adapters.enrichment import wikidata as wd
from frisco.domain.enrichment import COMPANY_FIELDS, CompanyRef

REF = CompanyRef(company_id="c1", cik="320193")
AGENT = "example-client/0.0 (contact: example.invalid)"
ITEM = "http://www.wikidata.org/entity/Q0000001"


def _row(field=None, value=None, item=ITEM, kind="literal"):
    row = {"item": {"type": "uri", "value": item}}
    if field:
        row["field"] = {"type": "literal", "value": field}
        row["value"] = {"type": kind, "value": value}
    return row


def _reply(*rows, status=200, headers=None, body=None):
    """application/sparql-results+json shape: hand-built, not recorded."""
    doc = {"head": {"vars": ["item", "field", "value"]}, "results": {"bindings": list(rows)}}
    return status, json.dumps(doc).encode() if body is None else body, headers or {}


class FakeHttps(urllib.request.HTTPSHandler):
    """Answers in place of the network, so urllib's redirect and error handling still run."""

    def __init__(self, *replies):
        super().__init__()
        self.replies, self.requests = list(replies), []

    def https_open(self, req):
        self.requests.append(req)
        reply = self.replies.pop(0)
        if isinstance(reply, Exception):
            raise reply
        status, body, headers = reply
        message = Message()
        for key, value in headers.items():
            message[key] = value
        response = urllib.response.addinfourl(io.BytesIO(body), message, req.full_url, status)
        response.msg = "hand-built"
        return response


def _setup(*replies, env=None):
    https, sleeps = FakeHttps(*replies), []  # time passes only when the adapter sleeps
    adapter = wd.WikidataEnrichment(
        {wd.USER_AGENT_ENV: AGENT} if env is None else env,
        opener=wd.build_opener(https),
        clock=lambda: sum(sleeps),
        sleep=sleeps.append,
    )
    return adapter, https, sleeps


def _values(result):
    return {f.name: f.value if f.value is not None else f.reason for f in result.fields}


@pytest.mark.parametrize("cik", ["320193", "0000320193"])  # padded and unpadded
def test_one_match_on_either_cik_form_returns_the_allow_listed_fields(cik):
    adapter, https, _ = _setup(
        _reply(
            _row("website", "https://example.invalid/", kind="uri"),
            _row("headquarters", "Example City"),
            _row("employee_count", "250"),
            _row("person_name", "dropped"),
        )
    )
    assert isinstance(adapter, EnrichmentPort)
    result = adapter.enrich(CompanyRef(company_id="c1", cik=cik))
    assert _values(result) == {name: "not_found" for name in COMPANY_FIELDS} | {
        "website": "https://example.invalid/",
        "headquarters": "Example City",
        "employee_count": 250,
    }
    assert {(f.source, f.fetched_at == result.fetched_at) for f in result.fields} == {
        ("wikidata", True)
    }
    (request,) = https.requests
    url = urllib.parse.urlsplit(request.full_url)
    assert (url.scheme, url.netloc, url.path) == ("https", "query.wikidata.org", "/sparql")
    query = urllib.parse.parse_qs(url.query)["query"][0]
    assert 'VALUES ?cik { "0000320193" "320193" }' in query and "wdt:P5531 ?cik" in query
    assert request.get_header("User-agent") == AGENT
    assert request.get_header("Accept") == "application/sparql-results+json"
    assert request.timeout == wd.TIMEOUT_SECONDS


def test_two_or_unusable_values_leave_the_field_empty():
    adapter, _, _ = _setup(
        _reply(
            _row("headquarters", "Example City"),
            _row("headquarters", "Other City"),
            _row("employee_count", "about 9"),
            _row("website", "javascript:alert(1)", kind="uri"),
        )
    )
    values = _values(adapter.enrich(REF))
    assert values["headquarters"] == "ambiguous"
    assert values["employee_count"] == values["website"] == "invalid_value"


@pytest.mark.parametrize(
    "reply, reason",
    [
        (_reply(), "not_found"),
        (_reply(_row(), _row(item=ITEM + "2")), "ambiguous"),
        (_reply(body=b"<html>"), "malformed_response"),
        (_reply(body=b'{"results": {}}'), "malformed_response"),
        (_reply(body=b" " * (wd.MAX_BYTES + 1)), "response_too_large"),
        (_reply(status=302, headers={"Location": "//example.invalid/"}), "source_unavailable"),
        (_reply(status=400), "source_unavailable"),
        (urllib.error.URLError("refused"), "source_unavailable"),
    ],
)
def test_no_answer_is_an_empty_result_after_one_call(reply, reason):
    adapter, https, _ = _setup(reply, _reply())  # a followed redirect or retry would use this
    assert set(_values(adapter.enrich(REF)).values()) == {reason}
    assert len(https.requests) == 1


@pytest.mark.parametrize("env", [{}, {wd.USER_AGENT_ENV: "  "}, {wd.USER_AGENT_ENV: "a\r\nb"}])
def test_without_a_usable_user_agent_no_call_is_made(env):
    adapter, https, _ = _setup(env=env)
    assert set(_values(adapter.enrich(REF)).values()) == {"user_agent_missing"}
    assert https.requests == []


@pytest.mark.parametrize(
    "failure, wait",
    [
        (_reply(status=429, headers={"Retry-After": "7"}), 7),
        (_reply(status=429, headers={"Retry-After": "99999"}), wd.MAX_RETRY_AFTER_SECONDS),
        (_reply(status=503), wd.MIN_INTERVAL_SECONDS),
        (TimeoutError(), wd.MIN_INTERVAL_SECONDS),
        (urllib.error.URLError(TimeoutError()), wd.MIN_INTERVAL_SECONDS),
    ],
)
def test_a_temporary_failure_is_retried_after_a_wait(failure, wait):
    adapter, https, sleeps = _setup(failure, _reply(_row("employee_count", "3")))
    assert _values(adapter.enrich(REF))["employee_count"] == 3
    assert (len(https.requests), sleeps) == (2, [wait])


@pytest.mark.parametrize("status, reason", [(429, "rate_limited"), (503, "source_unavailable")])
def test_retries_back_off_exponentially_and_stop(status, reason):
    adapter, https, sleeps = _setup(*[_reply(status=status)] * wd.MAX_ATTEMPTS)
    assert set(_values(adapter.enrich(REF)).values()) == {reason}
    assert len(https.requests) == wd.MAX_ATTEMPTS
    assert sleeps == [wd.MIN_INTERVAL_SECONDS, wd.MIN_INTERVAL_SECONDS * 2]


def test_calls_are_spaced_and_logs_carry_no_fetched_text(caplog):
    adapter, _, sleeps = _setup(_reply(_row("headquarters", "ZEBRA")), _reply())
    with caplog.at_level(logging.DEBUG):
        adapter.enrich(REF)
        adapter.enrich(REF)
    assert sleeps == [wd.MIN_INTERVAL_SECONDS]
    assert "company c1 source wikidata: ok" in caplog.text and "ZEBRA" not in caplog.text
