"""The repo's lint settings."""
from pathlib import Path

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
    assert settings.datasources["loki"] == "logql"
    assert "P8E80F9AEF21F6940" not in settings.datasources  # the uid Grafana generated before `loki`, retired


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
    "external_spans: [a]\n",
    "external_spans: {ingress: a}\n",
    "external_spans: {ingress: []}\n",
    "external_spans: {ingress: [1]}\n",
    "catalog: [a]\n",
    "catalog: {enabled: yes please}\n",
    "catalog: {file: ''}\n",
    "catalog: {level: loud}\n",
])
def test_a_malformed_file_is_a_value_error(tmp_path, text):
    write(tmp_path, text)
    with pytest.raises(ValueError, match="lint.yaml"):
        config.load(tmp_path)


def test_an_empty_file_is_the_defaults(tmp_path):
    write(tmp_path, "")
    assert not config.load(tmp_path).span_metrics.enabled


def test_external_spans_default_to_none_and_are_read_as_sets_per_service(tmp_path):
    assert config.load(tmp_path).external_spans == {}
    write(tmp_path, "external_spans:\n  ingress-nginx: [ingress app, ingress other]\n")
    assert config.load(tmp_path).external_spans == {"ingress-nginx": frozenset({"ingress app", "ingress other"})}


def test_the_settings_are_read_from_another_folder(tmp_path):
    folder = tmp_path / "observability" / "platform"
    folder.mkdir(parents=True)
    (folder / "lint.yaml").write_text("span_metrics: {enabled: true}\n", encoding="utf-8")
    assert config.load(tmp_path, Path("observability/platform")).span_metrics.enabled
    assert not config.load(tmp_path).span_metrics.enabled


def test_the_catalog_check_is_off_unless_the_repo_opts_in(tmp_path):
    assert config.load(tmp_path).catalog == config.Catalog(False, "catalog-info.yaml", "warn")
    write(tmp_path, "catalog: {enabled: true, file: docs/catalog.yaml, level: error}\n")
    assert config.load(tmp_path).catalog == config.Catalog(True, "docs/catalog.yaml", "error")
