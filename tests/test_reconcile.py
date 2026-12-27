"""Comparing a manifest with what the backends hold."""
import io
import json
import urllib.parse

import pytest

from observability_lint import reconcile

NOW = 1_000_000
BASE = "http://mimir"


class Backend:
    """A stand-in for the backends' JSON APIs: ``responses`` maps a URL path to what it returns, or to a function of the query."""

    def __init__(self, **responses):
        self.responses = responses
        self.urls = []

    def __call__(self, url):
        self.urls.append(url)
        parsed = urllib.parse.urlparse(url)
        query = urllib.parse.parse_qs(parsed.query)
        answer = self.responses.get(parsed.path, {})
        return answer(query) if callable(answer) else answer


def series(*names):
    return {"data": {"result": [{"metric": {"__name__": name}} for name in names]}}


def mimir(live=(), window=(), labels=None, values=None):
    """Mimir's answers: the series now, the names in the window, the labels per metric and the values per label."""
    labels, values = labels or {}, values or {}
    return Backend(**{
        "/prometheus/api/v1/query": series(*live),
        "/prometheus/api/v1/label/__name__/values": {"data": list(window)},
        "/prometheus/api/v1/labels": lambda query: {"data": labels.get(query["match[]"][0].split('__name__=~"')[1].split("|")[0].rstrip('"}'), [])},
        **{f"/prometheus/api/v1/label/{label}/values": {"data": found} for label, found in values.items()},
    })


def run_metrics(backend, manifest):
    return reconcile.metrics(backend, BASE, manifest, "svc", 3600, NOW)


def test_a_duration_reads_as_seconds_and_a_bad_one_is_an_error():
    assert [reconcile.seconds(text) for text in ("90s", "10m", "24h", "7d")] == [90, 600, 86400, 604800]
    with pytest.raises(ValueError, match="'soon' is not a duration"):
        reconcile.seconds("soon")


def test_a_declared_metric_becomes_the_series_the_backend_names():
    assert reconcile.variants("queue.depth", {}) == {"queue_depth"}
    assert reconcile.variants("lag", {"unit": "s"}) == {"lag", "lag_seconds"}
    assert reconcile.variants("lag_seconds", {"unit": "s"}) == {"lag_seconds"}
    assert reconcile.variants("sent", {"type": "counter", "unit": "By"}) == {"sent", "sent_bytes", "sent_total", "sent_bytes_total"}
    assert "wait_bucket" in reconcile.variants("wait", {"type": "histogram"})
    assert reconcile.family("wait_seconds_bucket") == "wait_seconds" and reconcile.family("sent_total") == "sent"


def test_a_clean_service_has_nothing_to_report():
    manifest = {"metrics": {"queue_depth": {"type": "gauge", "labels": {"queue": {"values": ["a", "b"]}}}}}
    backend = mimir(live=["queue_depth", "up", "target_info", "traces_span_metrics_calls_total"], window=["queue_depth"],
                    labels={"queue_depth": ["queue", "job", "instance"]}, values={"queue": ["a", "b"]})
    assert run_metrics(backend, manifest) == ([], [], [])


def test_an_emitted_metric_no_manifest_declares_is_an_error_and_a_gone_one_is_a_note():
    errors, warnings, notes = run_metrics(mimir(live=["extra_total", "extra_count"], window=["extra_total", "old_total"]), {})
    assert errors == ["metric 'extra' is emitted but no manifest declares it"]
    assert not warnings
    assert notes == ["metric 'old' was emitted in the window but is gone now"]


def test_an_instrumentation_metric_is_only_a_warning_when_the_manifest_ignores_that_scope():
    backend = mimir(live=["db_client_connection_count", "db_client_connection_usage", "queue_len"])
    manifest = {"ignore": {"scopes": ["opentelemetry.instrumentation."]}}
    errors, warnings, _ = run_metrics(backend, manifest)
    assert errors == ["metric 'queue_len' is emitted but no manifest declares it"]
    assert len(warnings) == 2 and "'db_client_connection' is emitted but not declared" in warnings[0]
    errors, warnings, _ = run_metrics(backend, {"ignore": {"scopes": ["other."]}})
    assert len(errors) == 3 and not warnings


def test_a_declared_metric_that_is_gone_or_never_seen_is_a_warning():
    manifest = {"metrics": {"gone": None, "never": {}}}
    _, warnings, _ = run_metrics(mimir(live=[], window=["gone"]), manifest)
    assert warnings == ["metric 'gone' is declared and was emitted in the window, but is not present now",
                        "metric 'never' is declared but was not emitted in the window"]


def test_a_label_the_manifest_does_not_declare_is_an_error():
    manifest = {"metrics": {"m": {"labels": {"queue": {"bounded_by": "x"}, "nope.dotted": None}}}}
    backend = mimir(live=["m"], labels={"m": ["queue", "guild", "job", "service_name", "nope_dotted"]})
    assert run_metrics(backend, manifest)[0] == ["metric 'm' has the label 'guild' in the backend that its manifest does not declare"]


def test_label_values_outside_the_list_or_over_the_bound_are_errors():
    manifest = {"metrics": {"m": {"labels": {"queue": {"values": ["a"]}, "guild": {"bounded_by": "guilds", "max_values": 2}}}}}
    backend = mimir(live=["m"], labels={"m": ["queue", "guild"]}, values={"queue": ["a", "b", "c", "d", "e", "f", "g"], "guild": ["1", "2", "3"]})
    errors = run_metrics(backend, manifest)[0]
    assert errors == ["metric 'm' label 'guild' has 3 values, over its max_values 2",
                      "metric 'm' label 'queue' has values the manifest does not list: b, c, d, e, f ..."]
    few = mimir(live=["m"], labels={"m": ["queue"]}, values={"queue": ["1", "x"]})
    assert run_metrics(few, {"metrics": {"m": {"labels": {"queue": {"values": [1]}}}}})[0] == [
        "metric 'm' label 'queue' has values the manifest does not list: x"]


def test_a_label_the_backend_does_not_have_or_that_is_unbounded_is_not_fetched():
    manifest = {"metrics": {"m": {"labels": {"queue": {"values": ["a"]}, "free": {"unbounded": "per user"}}}}}
    backend = mimir(live=["m"], labels={"m": ["free"]})
    assert run_metrics(backend, manifest) == ([], [], [])
    assert not any("/label/" in url and "__name__" not in url for url in backend.urls)


def tempo(names=(), tags=(), kept=()):
    """Tempo's answers: the span names, and the tags it lists for the service whichever scope they come from. ``kept``
    are the tags that a span outside the ignored scopes carries, which the search answers for one key at a time."""
    def search(query):
        key = query["q"][0].split(" && span.")[1].split(" != nil")[0]
        return {"traces": [{"traceID": "t"}] if key in kept else []}

    return Backend(**{
        "/api/v2/search/tag/span:name/values": {"tagValues": [{"type": "string", "value": name} for name in names] + [{}]},
        "/api/v2/search/tags": {"scopes": [{"name": "span", "tags": list(tags)}]},
        "/api/search": search,
    })


def run_spans(backend, manifest):
    return reconcile.spans(backend, "http://tempo", manifest, "svc", 3600, NOW)


def test_an_undeclared_span_or_attribute_is_an_error_and_a_missing_declared_span_is_a_warning():
    manifest = {"spans": {"a": {"attributes": {"x": {"unbounded": "y"}}}, "b": None}}
    errors, warnings, notes = run_spans(tempo(names=["a", "c"], tags=["x", "y", "code.lineno"]), manifest)
    assert errors == ["span 'c' is emitted but no manifest declares it",
                      "span attribute 'y' is emitted but no span in the manifest declares it"]
    assert warnings == ["span 'b' is declared but was not emitted in the window"]
    assert not notes


def test_ignored_prefixes_and_a_services_own_spans_are_respected():
    manifest = {"spans": {"a": {"attributes": {"x": {}}}, "b": {}},
                "services": {"svc": {"spans": ["a"]}}, "ignore": {"spans": ["GET "], "attributes": ["net."]}}
    errors, warnings, _ = run_spans(tempo(names=["a", "GET /x", "b"], tags=["x", "net.peer"]), manifest)
    assert errors == ["span 'b' is emitted but no manifest declares it"] and not warnings


def test_the_trace_filter_leaves_out_the_manifests_ignored_scopes():
    backend = tempo()
    run_spans(backend, {"ignore": {"scopes": ["opentelemetry.instrumentation.", "s3_client"]}})
    query = urllib.parse.parse_qs(urllib.parse.urlparse(backend.urls[0]).query)["q"][0]
    assert query == '{resource.service.name="svc" && instrumentation:name !~ "opentelemetry.instrumentation..*|s3_client.*"}'
    plain = tempo()
    run_spans(plain, {})
    assert urllib.parse.parse_qs(urllib.parse.urlparse(plain.urls[0]).query)["q"] == ['{resource.service.name="svc"}']


def test_an_attribute_only_an_ignored_scope_sets_is_not_drift():
    """Tempo lists a service's tags whichever scope sets them, so a tag is checked against the spans that are kept."""
    manifest = {"ignore": {"scopes": ["opentelemetry.instrumentation."]}}
    backend = tempo(tags=["http.method", "queue.id", "code.lineno"], kept=["queue.id"])
    errors = run_spans(backend, manifest)[0]
    assert errors == ["span attribute 'queue.id' is emitted but no span in the manifest declares it"]
    search = [urllib.parse.parse_qs(urllib.parse.urlparse(url).query) for url in backend.urls if "/api/search?" in url]
    assert [query["q"][0] for query in search] == [
        '{resource.service.name="svc" && span.http.method != nil && instrumentation:name !~ "opentelemetry.instrumentation..*"}',
        '{resource.service.name="svc" && span.queue.id != nil && instrumentation:name !~ "opentelemetry.instrumentation..*"}']
    assert all(query["limit"] == ["1"] for query in search)


def test_an_attribute_name_with_odd_characters_is_quoted_in_the_search():
    manifest = {"ignore": {"scopes": ["lib."]}}
    backend = tempo(tags=['odd key"'], kept=[])
    run_spans(backend, manifest)
    query = urllib.parse.parse_qs(urllib.parse.urlparse(backend.urls[-1]).query)["q"][0]
    assert 'span."odd key\\"" != nil' in query


def test_without_ignored_scopes_the_tag_list_is_taken_as_it_is():
    backend = tempo(tags=["x"])
    assert run_spans(backend, {})[0] == ["span attribute 'x' is emitted but no span in the manifest declares it"]
    assert not any("/api/search?" in url for url in backend.urls)


def test_run_joins_the_backends_it_was_given_and_defaults_to_now():
    manifest = {"spans": {"a": {}}}
    both = reconcile.run(lambda url: {}, manifest, "svc", {"mimir": BASE, "tempo": "http://tempo"}, 60, NOW)
    assert both.warnings == ["span 'a' is declared but was not emitted in the window"]
    assert reconcile.run(lambda url: {}, manifest, "svc", {"mimir": BASE}, 60, NOW) == ([], [], [])
    assert reconcile.run(lambda url: {}, manifest, "svc", {"tempo": "http://tempo"}, 60).warnings == both.warnings


class Response(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()


def test_http_get_decodes_json_and_names_the_url_on_failure(monkeypatch):
    monkeypatch.setattr(reconcile.urllib.request, "urlopen", lambda url, timeout: Response(json.dumps({"a": 1}).encode()))
    assert reconcile.http_get("http://x/y") == {"a": 1}
    monkeypatch.setattr(reconcile.urllib.request, "urlopen", lambda url, timeout: Response(b"not json"))
    with pytest.raises(RuntimeError, match="http://x/y"):
        reconcile.http_get("http://x/y")

    def refuse(url, timeout):
        raise OSError("connection refused")
    monkeypatch.setattr(reconcile.urllib.request, "urlopen", refuse)
    with pytest.raises(RuntimeError, match="connection refused"):
        reconcile.http_get("http://x/y")
    with pytest.raises(RuntimeError, match="not an http"):
        reconcile.http_get("file:///etc/passwd")
