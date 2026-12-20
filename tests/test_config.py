"""The repo's lint settings."""
import pytest

from observability_lint import config


def write(root, text):
    (root / "observability").mkdir(exist_ok=True)
    (root / "observability" / "lint.yaml").write_text(text, encoding="utf-8")


def test_defaults_when_there_is_no_file(tmp_path):
    settings = config.load(tmp_path)
    assert not settings.span_metrics.enabled
    assert settings.span_metrics.metrics == {"traces_span_metrics_calls", "traces_span_metrics_duration_bucket",
                                             "traces_span_metrics_duration_count", "traces_span_metrics_duration_sum"}
    assert {"service_name", "span_name", "span_kind", "status_code"} <= settings.span_metrics.labels
    assert settings.datasources["mimir"] == "promql"


def test_everything_can_be_overridden_and_extra_labels_are_added(tmp_path):
    write(tmp_path, """
span_metrics:
  enabled: true
  prefix: spans
  metrics: [calls]
  labels: [service_name]
  extra_labels: [http_status_code]
datasources:
  other: logql
""")
    settings = config.load(tmp_path)
    assert settings.span_metrics == config.SpanMetrics(True, "spans", frozenset({"spans_calls"}),
                                                       frozenset({"service_name", "http_status_code"}))
    assert settings.datasources["other"] == "logql" and settings.datasources["tempo"] == "traceql"


@pytest.mark.parametrize("text", [
    "- a\n",
    "span_metrics: [a]\n",
    "span_metrics: {enabled: yes please}\n",
    "span_metrics: {prefix: ''}\n",
    "span_metrics: {metrics: calls}\n",
    "span_metrics: {extra_labels: [1]}\n",
    "datasources: [mimir]\n",
    "datasources: {mimir: sql}\n",
])
def test_a_malformed_file_is_a_value_error(tmp_path, text):
    write(tmp_path, text)
    with pytest.raises(ValueError, match="lint.yaml"):
        config.load(tmp_path)


def test_an_empty_file_is_the_defaults(tmp_path):
    write(tmp_path, "")
    assert not config.load(tmp_path).span_metrics.enabled
