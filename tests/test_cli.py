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


def reconcile_args(tmp_path, *extra, manifest="service: svc\nmetrics:\n  m: {}\n"):
    path = tmp_path / "telemetry.yaml"
    path.write_text(manifest, encoding="utf-8")
    return ["reconcile", "--manifest", str(path), *extra]


def test_reconcile_needs_a_service_and_a_backend(tmp_path, capsys):
    assert cli.main(reconcile_args(tmp_path, "--mimir", "http://m", manifest="metrics: {}\n")) == 2
    assert cli.main(reconcile_args(tmp_path)) == 2
    assert "reconcile needs --service" in capsys.readouterr().err


def test_reconcile_prints_the_report_and_fails_on_an_error(tmp_path, capsys, monkeypatch):
    def fake(url):
        if url.endswith("__name__/values") or "/label/__name__/values" in url:
            return {"data": ["extra"]}
        return {"data": {"result": [{"metric": {"__name__": "extra"}}]}}
    monkeypatch.setattr(cli.reconcile, "http_get", fake)
    assert cli.main(reconcile_args(tmp_path, "--mimir", "http://m")) == 1
    out = capsys.readouterr().out
    assert "FAIL: metric 'extra' is emitted but no manifest declares it" in out
    assert "warning: metric 'm' is declared but was not emitted in the window" in out
    assert "svc: 1 error(s), 1 warning(s), 0 note(s)" in out


def test_reconcile_passes_a_service_that_matches_and_names_the_service_flag(tmp_path, capsys, monkeypatch):
    monkeypatch.setattr(cli.reconcile, "http_get", lambda url: {})
    assert cli.main(reconcile_args(tmp_path, "--service", "other", "--tempo", "http://t", manifest="spans: {}\n")) == 0
    assert "other: 0 error(s)" in capsys.readouterr().out


def test_reconcile_exits_2_when_a_backend_cannot_be_reached_or_the_window_is_wrong(tmp_path, capsys, monkeypatch):
    def refuse(url):
        raise RuntimeError(f"{url}: connection refused")
    monkeypatch.setattr(cli.reconcile, "http_get", refuse)
    assert cli.main(reconcile_args(tmp_path, "--mimir", "http://m")) == 2
    assert "connection refused" in capsys.readouterr().err
    assert cli.main(reconcile_args(tmp_path, "--mimir", "http://m", "--window", "soon")) == 2
    assert "not a duration" in capsys.readouterr().err


def system_folder(tmp_path, datasource="mimir"):
    """A folder with a dashboard and an alert that read other components' metrics, and no telemetry.yaml."""
    folder = tmp_path / "observability" / "systems" / "demo"
    (folder / "dashboards").mkdir(parents=True)
    (folder / "alerts").mkdir()
    (folder / "dashboards" / "d.json").write_text(json.dumps({"uid": "demo", "panels": [
        {"id": 1, "type": "stat", "title": "t", "datasource": {"uid": datasource},
         "targets": [{"expr": 'sum(traces_span_metrics_calls{service_name="other", span_name="x"})'}]}]}), encoding="utf-8")
    return ["check", str(tmp_path), "--folder", "observability/systems/demo", "--no-manifests"]


def test_no_manifests_checks_a_folder_that_reads_other_components_telemetry(tmp_path, capsys):
    args = system_folder(tmp_path)
    assert cli.main(args) == 0
    out = capsys.readouterr().out
    assert "manifest(s)" not in out and "1 quer(ies) in observability/systems/demo/" in out
    assert cli.main(args[:-1]) == 1
    assert "--no-manifests if it only reads" in capsys.readouterr().err


def test_no_manifests_still_checks_the_datasource(tmp_path, capsys):
    assert cli.main(system_folder(tmp_path, datasource="nope")) == 1
    assert "datasource 'nope' is not one of" in capsys.readouterr().out


def catalog_repo(tmp_path, level):
    repo(tmp_path, f"catalog: {{enabled: true, level: {level}}}\n", "up")
    (tmp_path / "catalog-info.yaml").write_text(
        "kind: Component\nmetadata: {name: a}\nspec: {type: service, owner: o, lifecycle: l}\n", encoding="utf-8")


def test_catalog_findings_are_warnings_by_default(tmp_path, capsys):
    catalog_repo(tmp_path, "warn")
    assert cli.main(["check", str(tmp_path)]) == 0
    assert "warning: component 'a' has no spec.system" in capsys.readouterr().out


def test_catalog_findings_fail_the_check_at_level_error(tmp_path, capsys):
    catalog_repo(tmp_path, "error")
    assert cli.main(["check", str(tmp_path)]) == 1
    assert "FAIL: component 'a' has no spec.system" in capsys.readouterr().out
