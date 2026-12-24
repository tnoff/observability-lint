"""The command line."""
import json

import pytest

from observability_lint import cli


def test_check_reports_what_the_manifests_declare(tmp_path, capsys):
    (tmp_path / "telemetry.yaml").write_text("spans:\n  a: {}\nmetrics:\n  m: {}\n", encoding="utf-8")
    assert cli.main(["check", str(tmp_path)]) == 0
    assert capsys.readouterr().out == ("1 manifest(s): 1 metrics, 1 spans, 0 logs\n"
                                        "0 quer(ies) in observability/\n")


def test_check_fails_when_there_is_no_manifest(tmp_path, capsys):
    assert cli.main(["check", str(tmp_path)]) == 1
    assert f"no telemetry.yaml under {tmp_path}" in capsys.readouterr().err


def test_a_command_is_required():
    with pytest.raises(SystemExit):
        cli.main([])


def repo(tmp_path, lint_yaml, expr):
    (tmp_path / "telemetry.yaml").write_text("service: eastbay\nspans:\n  a: {}\n", encoding="utf-8")
    folder = tmp_path / "observability"
    (folder / "dashboards").mkdir(parents=True)
    (folder / "dashboards" / "d.json").write_text(json.dumps({"panels": [
        {"title": "P", "datasource": {"uid": "mimir"}, "targets": [{"refId": "A", "expr": expr}]}]}), encoding="utf-8")
    if lint_yaml is not None:
        (folder / "lint.yaml").write_text(lint_yaml, encoding="utf-8")


def test_check_fails_on_a_wrong_span_metric_and_warns_on_an_unknown_service(tmp_path, capsys):
    repo(tmp_path, "span_metrics: {enabled: true}\n",
         'rate(traces_span_metrics_calls_total{service_name="ghost"}[5m])')
    assert cli.main(["check", str(tmp_path)]) == 1
    out = capsys.readouterr().out
    assert "FAIL: d.json: P (A): 'traces_span_metrics_calls_total' is not a span metric" in out
    assert "warning: d.json: P (A): service_name 'ghost'" in out


def test_check_passes_a_correct_repo(tmp_path, capsys):
    repo(tmp_path, "span_metrics: {enabled: true}\n", 'rate(traces_span_metrics_calls{service_name="eastbay"}[5m])')
    assert cli.main(["check", str(tmp_path)]) == 0
    assert "1 quer(ies) in observability/" in capsys.readouterr().out


def test_check_exits_2_on_a_bad_lint_yaml(tmp_path, capsys):
    repo(tmp_path, "span_metrics: [a]\n", "up")
    assert cli.main(["check", str(tmp_path)]) == 2
    assert "span_metrics must be a mapping" in capsys.readouterr().err


def test_check_fails_on_an_unknown_datasource_and_warns_when_a_serving_service_has_no_alert(tmp_path, capsys):
    repo(tmp_path, "span_metrics: {enabled: true}\n", "up")
    (tmp_path / "telemetry.yaml").write_text("service: eastbay\nspans:\n  GET:\n    kind: server\n", encoding="utf-8")
    dashboard = tmp_path / "observability" / "dashboards" / "d.json"
    dashboard.write_text(json.dumps({"panels": [{"title": "P", "datasource": {"uid": "elsewhere"},
                                                 "targets": [{"refId": "A", "expr": "up"}]}]}), encoding="utf-8")
    assert cli.main(["check", str(tmp_path)]) == 1
    out = capsys.readouterr().out
    assert "FAIL: d.json: P (A): datasource 'elsewhere' is not one of" in out
    assert "warning: service 'eastbay' has SERVER or CONSUMER spans but no alert rule" in out


def test_a_repo_without_observability_gets_no_alert_warnings(tmp_path, capsys):
    (tmp_path / "telemetry.yaml").write_text("service: eastbay\nspans:\n  GET:\n    kind: server\n", encoding="utf-8")
    assert cli.main(["check", str(tmp_path)]) == 0
    assert "warning" not in capsys.readouterr().out


def test_check_reports_a_long_uid_and_a_short_row(tmp_path, capsys):
    repo(tmp_path, None, "up")
    dashboard = tmp_path / "observability" / "dashboards" / "d.json"
    dashboard.write_text(json.dumps({"uid": "x" * 41, "panels": [{"title": "P", "gridPos": {"x": 0, "y": 0, "w": 12, "h": 4}}]}),
                         encoding="utf-8")
    assert cli.main(["check", str(tmp_path)]) == 1
    out = capsys.readouterr().out
    assert "FAIL: d.json: uid" in out
    assert "warning: d.json: row at y=0 fills 12 of 24 columns" in out


def platform(tmp_path, expr):
    """A repo whose dashboards live in observability/platform, with a manifest there and another elsewhere."""
    folder = tmp_path / "observability" / "platform"
    (folder / "dashboards").mkdir(parents=True)
    (folder / "dashboards" / "d.json").write_text(json.dumps({"panels": [
        {"title": "P", "datasource": {"uid": "mimir"}, "targets": [{"refId": "A", "expr": expr}]}]}), encoding="utf-8")
    (folder / "telemetry.yaml").write_text("source: manual\nmetrics:\n  kube_pod_info:\n    labels:\n      namespace: {bounded_by: x}\n", encoding="utf-8")
    (tmp_path / "telemetry.yaml").write_text("metrics:\n  elsewhere: {}\n", encoding="utf-8")
    return ["check", str(tmp_path), "--folder", "observability/platform"]


def test_check_reads_another_folder_and_only_its_manifests(tmp_path, capsys):
    assert cli.main(platform(tmp_path, 'kube_pod_info{namespace="a"}')) == 0
    assert capsys.readouterr().out == ("1 manifest(s): 1 metrics, 0 spans, 0 logs\n"
                                        "1 quer(ies) in observability/platform/\n")


def test_check_fails_on_a_metric_no_manifest_declares(tmp_path, capsys):
    assert cli.main(platform(tmp_path, "kube_pod_ghost")) == 1
    assert "FAIL: d.json: P (A): 'kube_pod_ghost' is not a metric any manifest declares" in capsys.readouterr().out


def test_check_fails_when_the_folder_has_no_manifest(tmp_path, capsys):
    assert cli.main(["check", str(tmp_path), "--folder", "observability/platform"]) == 1
    assert f"no telemetry.yaml under {tmp_path / 'observability' / 'platform'}" in capsys.readouterr().err
