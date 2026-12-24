"""The span-metrics check."""
from observability_lint import checks, config, manifests
from observability_lint.queries import Query


def settings(tmp_path, text="span_metrics:\n  enabled: true\n  extra_labels: [http_status_code]\n"):
    (tmp_path / "observability").mkdir(exist_ok=True)
    (tmp_path / "observability" / "lint.yaml").write_text(text, encoding="utf-8")
    return config.load(tmp_path)


def run(tmp_path, text, datasource="mimir", services=frozenset(), yaml_text=None, span_names=frozenset()):
    cfg = settings(tmp_path) if yaml_text is None else settings(tmp_path, yaml_text)
    return checks.check_span_metrics(Query("d.json: p (A)", datasource, text), cfg, set(services), frozenset(span_names))


GOOD = 'sum by (service_name) (rate(traces_span_metrics_calls{service_name="eastbay", span_kind="SPAN_KIND_SERVER", http_status_code=~"5.."}[5m]))'


def test_a_correct_query_passes(tmp_path):
    assert run(tmp_path, GOOD, services={"eastbay"}) == ([], [])


def test_other_languages_other_datasources_and_other_metrics_are_not_judged(tmp_path):
    assert run(tmp_path, "traces_span_metrics_bogus", datasource="tempo") == ([], [])
    assert run(tmp_path, "traces_span_metrics_bogus", datasource=None) == ([], [])
    assert run(tmp_path, "rate(node_cpu_seconds_total[5m])") == ([], [])


def test_span_metrics_must_be_enabled(tmp_path):
    errors, _ = run(tmp_path, GOOD, yaml_text="")
    assert errors == ["d.json: p (A): reads span metrics, but observability/lint.yaml does not set span_metrics.enabled"]


def test_an_unknown_metric_name_is_an_error(tmp_path):
    errors, _ = run(tmp_path, "rate(traces_span_metrics_calls_total[5m])")
    assert len(errors) == 1 and "'traces_span_metrics_calls_total' is not a span metric" in errors[0]


def test_an_unknown_label_is_an_error_and_a_declared_extra_label_is_not(tmp_path):
    errors, _ = run(tmp_path, 'traces_span_metrics_calls{guild="1", http_status_code="200"}')
    assert len(errors) == 1 and "has no label 'guild'" in errors[0]


def test_a_span_kind_or_status_code_that_no_series_carries_is_an_error(tmp_path):
    errors, _ = run(tmp_path, 'traces_span_metrics_calls{span_kind="SERVER", status_code=~"STATUS_CODE_ERROR|ERROR"}')
    assert len(errors) == 2
    assert "span_kind 'SERVER' is not one of SPAN_KIND_" in errors[0]
    assert "status_code 'ERROR' is not one of STATUS_CODE_" in errors[1]
    assert run(tmp_path, 'traces_span_metrics_calls{span_kind=~"SPAN_KIND_.*", status_code="STATUS_CODE_OK"}') == ([], [])
    assert run(tmp_path, 'traces_span_metrics_calls{span_name="GET /", span_kind="$kind"}') == ([], [])


def test_a_service_no_manifest_declares_is_a_warning_unless_it_is_a_variable_or_unknown(tmp_path):
    _, warnings = run(tmp_path, 'traces_span_metrics_calls{service_name="ghost"}', services={"eastbay"})
    assert warnings == ["d.json: p (A): service_name 'ghost' is not a service any manifest in this repo declares"]
    assert run(tmp_path, 'traces_span_metrics_calls{service_name="$service"}', services={"eastbay"}) == ([], [])
    assert run(tmp_path, 'traces_span_metrics_calls{service_name="ghost"}') == ([], [])
    assert run(tmp_path, 'traces_span_metrics_calls{service_name=~"ghost"}', services={"eastbay"}) == ([], [])


def test_grouping_by_a_missing_label_is_an_error_only_when_every_series_is_a_span_metric(tmp_path):
    errors, _ = run(tmp_path, "sum by (guild) (traces_span_metrics_calls)")
    assert len(errors) == 1 and "grouping by 'guild'" in errors[0]
    assert run(tmp_path, "sum by (le) (rate(traces_span_metrics_duration_bucket[5m]))") == ([], [])
    assert run(tmp_path, "sum by (guild) (traces_span_metrics_calls) / on(guild) kube_x") == ([], [])
    assert run(tmp_path, "sum by (guild) ({a='b'} + traces_span_metrics_calls)") == ([], [])


def test_a_datasource_must_be_provided_a_built_in_or_a_variable(tmp_path):
    cfg = settings(tmp_path)
    for uid in (None, "mimir", "tempo", "-- Mixed --", "grafana", "${DS}", "$ds", "[[ds]]"):
        assert checks.check_datasource(Query("w", uid, "up"), cfg) == ([], [])
    errors, _ = checks.check_datasource(Query("d.json: p (A)", "prometheus", "up"), cfg)
    assert len(errors) == 1 and "datasource 'prometheus' is not one of" in errors[0] and "mimir" in errors[0]


def test_a_datasource_can_be_added_in_lint_yaml(tmp_path):
    cfg = settings(tmp_path, "datasources:\n  extra: promql\n")
    assert checks.check_datasource(Query("w", "extra", "up"), cfg) == ([], [])


def test_a_serving_service_without_an_alert_that_names_it_is_a_warning(tmp_path):
    found = [Query("d", "mimir", 'rate(x{service_name="eastbay"}[5m])'),
             Query("a", "mimir", 'rate(x{service_name="worker"}[5m]) > 1', "alert")]
    assert checks.check_error_rates({"worker"}, found) == ([], [])
    _, warnings = checks.check_error_rates({"eastbay", "worker"}, found)
    assert warnings == ["service 'eastbay' has SERVER or CONSUMER spans but no alert rule in observability/alerts/ names it"]


SPAN = 'sum(rate(traces_span_metrics_calls{service_name="svc", span_name="app.poll"}[5m]))'


def test_a_span_name_a_manifest_declares_passes(tmp_path):
    assert run(tmp_path, SPAN, services={"svc"}, span_names={"app.poll", "app.other"}) == ([], [])


def test_a_span_name_no_manifest_declares_is_an_error(tmp_path):
    errors, _ = run(tmp_path, SPAN.replace("app.poll", "app.pol"), services={"svc"}, span_names={"app.poll"})
    assert len(errors) == 1
    assert "span_name 'app.pol' is not a span any manifest in this repo declares" in errors[0]


def test_span_names_are_not_judged_when_no_manifest_declares_a_span_or_for_regexes_and_variables(tmp_path):
    assert run(tmp_path, SPAN.replace("app.poll", "anything")) == ([], [])
    regex = SPAN.replace('span_name="app.poll"', 'span_name=~"app[.](poll|gone)"')
    assert run(tmp_path, regex, span_names={"app.poll"}) == ([], [])
    variable = SPAN.replace('span_name="app.poll"', 'span_name="$span"')
    assert run(tmp_path, variable, span_names={"app.poll"}) == ([], [])


EXTERNAL = "span_metrics:\n  enabled: true\nexternal_spans:\n  edge: [edge app]\n"
EDGE = 'sum(rate(traces_span_metrics_calls{service_name="edge", span_name="edge app"}[5m]))'


def test_a_declared_external_span_passes_without_a_service_warning(tmp_path):
    assert run(tmp_path, EDGE, services={"svc"}, span_names={"app.poll"}, yaml_text=EXTERNAL) == ([], [])


def test_an_external_service_reads_only_the_span_names_declared_for_it(tmp_path):
    errors, _ = run(tmp_path, EDGE.replace("edge app", "edge nope"), services={"svc"}, span_names={"app.poll"}, yaml_text=EXTERNAL)
    assert len(errors) == 1
    assert "span_name 'edge nope' is not a span external_spans declares for that service" in errors[0]
    # the repo's own span names do not leak into an external service, and the reverse
    errors, _ = run(tmp_path, EDGE.replace("edge app", "app.poll"), services={"svc"}, span_names={"app.poll"}, yaml_text=EXTERNAL)
    assert len(errors) == 1
    errors, _ = run(tmp_path, SPAN.replace("app.poll", "edge app"), services={"svc"}, span_names={"app.poll"},
                    yaml_text=EXTERNAL)
    assert len(errors) == 1 and "any manifest in this repo declares" in errors[0]


def test_a_service_that_is_not_external_still_warns(tmp_path):
    _, warnings = run(tmp_path, EDGE.replace('"edge"', '"other"'), services={"svc"}, yaml_text=EXTERNAL)
    assert len(warnings) == 1 and "service_name 'other' is not a service any manifest" in warnings[0]


DECLARED = {
    "kube_pod_info": {"type": "gauge", "labels": {"namespace": {"bounded_by": "x"}, "pod": {"bounded_by": "x"}}},
    "kube_node_status_condition": {"type": "gauge", "labels": {"condition": {"values": ["Ready", "DiskPressure"]}, "status": {"values": ["true", "false"]}}},
    "loki_request_duration_seconds": {"type": "histogram", "labels": {"status_code": {"bounded_by": "x"}}},
    "loki_discarded_samples_total": {"type": "counter"},
}


def metrics(tmp_path, text, declared=None, datasource="mimir"):
    return checks.check_metrics(Query("d.json: p (A)", datasource, text), settings(tmp_path), DECLARED if declared is None else declared)


def test_a_declared_metric_with_declared_labels_passes(tmp_path):
    assert metrics(tmp_path, 'sum by (namespace) (kube_pod_info{namespace="a", job="kube-state-metrics"})') == ([], [])
    assert metrics(tmp_path, 'sum(rate(loki_discarded_samples_total[5m]))') == ([], [])


def test_a_histograms_series_suffixes_resolve_to_it(tmp_path):
    assert metrics(tmp_path, 'sum by (le, status_code) (rate(loki_request_duration_seconds_bucket[5m]))') == ([], [])
    errors, _ = metrics(tmp_path, "loki_discarded_samples_total_bucket")
    assert len(errors) == 1 and "'loki_discarded_samples_total_bucket' is not a metric any manifest declares" in errors[0]


def test_an_undeclared_metric_is_an_error(tmp_path):
    errors, warnings = metrics(tmp_path, "rate(node_cpu_seconds_total[5m])")
    assert not warnings
    assert errors == ["d.json: p (A): 'node_cpu_seconds_total' is not a metric any manifest declares"]


def test_an_undeclared_label_is_an_error_and_scrape_labels_are_not(tmp_path):
    errors, _ = metrics(tmp_path, 'kube_pod_info{node="a", instance="b", job="c"}')
    assert len(errors) == 1 and "'kube_pod_info' has no label 'node' (labels: namespace, pod)" in errors[0]
    errors, _ = metrics(tmp_path, "loki_discarded_samples_total{reason=\"x\"}")
    assert len(errors) == 1 and "(labels: none)" in errors[0]


def test_a_value_outside_a_declared_enum_is_an_error(tmp_path):
    errors, _ = metrics(tmp_path, 'kube_node_status_condition{condition="Reddy", status=~"true|maybe"}')
    assert len(errors) == 2
    assert "condition 'Reddy' is not one of Ready, DiskPressure" in errors[0]
    assert "status 'maybe' is not one of true, false" in errors[1]
    assert metrics(tmp_path, 'kube_node_status_condition{condition=~"Ready|DiskPressure", status!="false"}') == ([], [])
    assert metrics(tmp_path, 'kube_node_status_condition{condition=~".*", status="$status"}') == ([], [])


def test_a_grouping_label_must_be_on_a_metric_the_query_reads(tmp_path):
    errors, _ = metrics(tmp_path, "sum by (node) (kube_pod_info)")
    assert errors == ["d.json: p (A): grouping by 'node', which none of the metrics it reads has"]
    assert metrics(tmp_path, "kube_pod_info and on (namespace, pod) kube_pod_info") == ([], [])


def test_grouping_is_not_judged_when_labels_are_rewritten_or_a_selector_is_unjudged(tmp_path):
    assert metrics(tmp_path, 'sum by (reason) (label_replace(kube_pod_info, "reason", "x", "", ""))') == ([], [])
    assert metrics(tmp_path, "sum by (node) (kube_pod_info * on (pod) {__name__=~\"x\"})") == ([], [])
    errors, _ = metrics(tmp_path, "sum by (node) (ghost_metric)")
    assert len(errors) == 1 and "not a metric any manifest declares" in errors[0]


def test_span_metrics_built_in_series_and_scrape_series_are_not_judged(tmp_path):
    assert metrics(tmp_path, 'sum(traces_span_metrics_calls{service_name="x"}) / up{job="a"} + scrape_duration_seconds + ALERTS') == ([], [])


def test_nothing_is_judged_without_declared_metrics_or_for_another_language(tmp_path):
    assert metrics(tmp_path, "ghost_metric", declared={}) == ([], [])
    assert metrics(tmp_path, "ghost_metric", datasource="tempo") == ([], [])
    assert metrics(tmp_path, "ghost_metric", datasource=None) == ([], [])


def test_a_metric_declared_with_dots_and_an_empty_entry_still_resolves(tmp_path):
    assert metrics(tmp_path, "orders_placed", declared=manifests.metrics([{"metrics": {"orders.placed": None}}])) == ([], [])
