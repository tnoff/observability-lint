"""Reading queries out of dashboards and alert rule groups."""
import json
from pathlib import Path

import yaml

from observability_lint import queries

DASHBOARD = {
    "panels": [
        {"id": 1, "title": "Rate", "datasource": {"uid": "mimir"},
         "targets": [{"refId": "A", "expr": "rate(a_total[5m])"}, {"refId": "B", "expr": "  "}]},
        {"id": 2, "type": "row", "collapsed": True, "panels": [
            {"id": 3, "datasource": {"uid": "mimir"},
             "targets": [{"refId": "A", "datasource": {"uid": "loki"}, "expr": "{app=\"x\"}"}]},
            {"id": 4, "title": "Traces", "targets": [{"refId": "A", "datasource": "tempo", "query": "{ name = \"s\" }"}]},
        ]},
        {"id": 5, "title": "Text only", "targets": [{"refId": "A"}]},
    ],
    "templating": {"list": [
        {"name": "svc", "type": "query", "datasource": {"uid": "mimir"},
         "query": {"query": "label_values(up, service)", "refId": "x"}},
        {"name": "old", "type": "query", "query": "label_values(up, job)"},
        {"name": "fixed", "type": "custom", "query": "a,b"},
        {"name": "empty", "type": "query", "query": {"refId": "x"}},
    ]},
}


def test_dashboard_queries_come_from_panels_rows_and_variables(tmp_path):
    path = tmp_path / "d.json"
    path.write_text(json.dumps(DASHBOARD), encoding="utf-8")
    assert queries.dashboard_queries(path) == [
        queries.Query("d.json: Rate (A)", "mimir", "rate(a_total[5m])"),
        queries.Query("d.json: panel 3 (A)", "loki", '{app="x"}'),
        queries.Query("d.json: Traces (A)", "tempo", '{ name = "s" }'),
        queries.Query("d.json: variable $svc", "mimir", "label_values(up, service)"),
        queries.Query("d.json: variable $old", None, "label_values(up, job)"),
    ]


def test_a_panel_without_ids_or_targets_is_named_anyway(tmp_path):
    path = tmp_path / "d.json"
    path.write_text(json.dumps({"panels": [{"targets": [{"expr": "up"}]}]}), encoding="utf-8")
    assert queries.dashboard_queries(path) == [queries.Query("d.json: panel ? (?)", None, "up")]


def test_a_library_panel_model_gives_its_targets(tmp_path):
    path = tmp_path / "p.json"
    model = {"name": "S3", "title": "S3 calls", "datasource": {"uid": "mimir"}, "targets": [{"refId": "A", "expr": "sum(up)"}, {"refId": "B"}]}
    path.write_text(json.dumps(model), encoding="utf-8")
    assert queries.library_panel_queries(path) == [queries.Query("p.json: S3 calls (A)", "mimir", "sum(up)")]


RULE_GROUP = {
    "apiVersion": "grafana.integreatly.org/v1beta1", "kind": "GrafanaAlertRuleGroup", "metadata": {"name": "g"},
    "spec": {"folderRef": "f", "interval": "1m", "rules": [{
        "title": "High errors", "condition": "B", "data": [
            {"refId": "A", "datasourceUid": "mimir", "model": {"expr": "rate(e_total[5m])", "refId": "A"}},
            {"refId": "B", "datasourceUid": "__expr__", "model": {"expression": "A", "type": "threshold"}},
            {"refId": "C", "datasourceUid": "tempo", "model": {"query": "{ status = error }"}},
        ]}, {"data": [{"datasourceUid": "mimir", "model": {"expr": "up"}}]}]},
}


def test_alert_queries_skip_server_side_expressions_and_other_kinds(tmp_path):
    path = tmp_path / "a.yaml"
    other = {"kind": "GrafanaFolder", "spec": {}}
    path.write_text(yaml.safe_dump_all([RULE_GROUP, other, None, "text"]), encoding="utf-8")
    assert queries.alert_queries(path) == [
        queries.Query("a.yaml: rule 'High errors' (A)", "mimir", "rate(e_total[5m])", "alert"),
        queries.Query("a.yaml: rule 'High errors' (C)", "tempo", "{ status = error }", "alert"),
        queries.Query("a.yaml: rule '?' (?)", "mimir", "up", "alert"),
    ]


def test_read_walks_the_observability_folder_dashboards_first(tmp_path):
    folder = tmp_path / "observability"
    (folder / "dashboards").mkdir(parents=True)
    (folder / "library-panels").mkdir()
    (folder / "alerts").mkdir()
    (folder / "library-panels" / "p.json").write_text(json.dumps({"name": "P", "targets": [{"expr": "sum(up)"}]}), encoding="utf-8")
    (folder / "dashboards" / "d.json").write_text(json.dumps({"panels": [{"targets": [{"expr": "up"}]}]}), encoding="utf-8")
    (folder / "alerts" / "a.yml").write_text(yaml.safe_dump(RULE_GROUP), encoding="utf-8")
    (folder / "alerts" / "notes.txt").write_text("not read", encoding="utf-8")
    assert [query.where.split(":")[0] for query in queries.read(tmp_path)] == ["d.json", "p.json", "a.yml", "a.yml", "a.yml"]


def test_a_repo_without_observability_has_no_queries(tmp_path):
    assert not queries.read(tmp_path)


def test_read_takes_another_folder(tmp_path):
    folder = tmp_path / "observability" / "platform"
    (folder / "dashboards").mkdir(parents=True)
    (folder / "dashboards" / "d.json").write_text(json.dumps({"panels": [{"targets": [{"expr": "up"}]}]}), encoding="utf-8")
    assert [query.where for query in queries.read(tmp_path, Path("observability/platform"))] == ["d.json: panel ? (?)"]
    assert not queries.read(tmp_path)
