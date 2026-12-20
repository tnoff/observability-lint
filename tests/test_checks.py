"""The span-metrics check."""
from observability_lint import checks, config
from observability_lint.queries import Query


def settings(tmp_path, text="span_metrics:\n  enabled: true\n  extra_labels: [http_status_code]\n"):
    (tmp_path / "observability").mkdir(exist_ok=True)
    (tmp_path / "observability" / "lint.yaml").write_text(text, encoding="utf-8")
    return config.load(tmp_path)


def run(tmp_path, text, datasource="mimir", services=frozenset(), yaml_text=None):
    cfg = settings(tmp_path) if yaml_text is None else settings(tmp_path, yaml_text)
    return checks.check_span_metrics(Query("d.json: p (A)", datasource, text), cfg, set(services))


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
