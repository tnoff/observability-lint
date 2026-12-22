"""The generated alert rules and dashboard."""
import json

import pytest
import yaml

from observability_lint import cli, generate, layout, queries

RULE_ARGS = ("oke-utilities", "jwks", "jwks-publisher", "JWKS Publisher", "every 10 minutes", "1h")


def test_the_two_rules_have_uids_titles_and_queries_for_the_service():
    success, absent = generate.span_rules(*RULE_ARGS)
    assert (success["uid"], absent["uid"]) == ("oke-utilities-jwks-span-success", "oke-utilities-jwks-spans-absent")
    assert (success["title"], absent["title"]) == ("JWKS Publisher Span Success Rate Low", "JWKS Publisher Spans Missing")
    assert success["data"][0]["model"]["expr"] == (
        'sum(increase(traces_span_metrics_calls{service_name="jwks-publisher", status_code!="STATUS_CODE_ERROR"}[30m])) / '
        'sum(increase(traces_span_metrics_calls{service_name="jwks-publisher"}[30m]))')
    assert absent["data"][0]["model"]["expr"] == 'absent_over_time(traces_span_metrics_calls{service_name="jwks-publisher"}[1h])'


def test_success_fires_below_the_threshold_and_absent_fires_on_any_result_and_neither_on_no_data():
    success, absent = generate.span_rules(*RULE_ARGS)
    assert success["data"][1]["model"]["conditions"][0]["evaluator"] == {"type": "lt", "params": [0.99]}
    assert absent["data"][1]["model"]["conditions"][0]["evaluator"] == {"type": "gt", "params": [0]}
    assert success["noDataState"] == absent["noDataState"] == "OK"
    assert success["data"][0]["relativeTimeRange"]["from"] == 1800


def test_the_success_window_sets_the_look_back_and_the_query_range():
    success = generate.span_rules(*RULE_ARGS, success_window="2h")[0]
    assert success["data"][0]["relativeTimeRange"]["from"] == 7200
    assert "[2h]" in success["data"][0]["model"]["expr"]


@pytest.mark.parametrize("window", ["", "m", "30", "1.5h", "5w"])
def test_a_window_that_is_not_a_duration_is_refused(window):
    with pytest.raises(ValueError, match="is not a duration"):
        generate.span_rules(*RULE_ARGS, success_window=window)
    with pytest.raises(ValueError, match="is not a duration"):
        generate.span_rules(*RULE_ARGS[:5], window)


@pytest.mark.parametrize("window, seconds", [("45s", 45), ("30m", 1800), ("36h", 129600), ("2d", 172800)])
def test_the_look_back_reads_each_unit(window, seconds):
    assert generate.span_rules(*RULE_ARGS, success_window=window)[0]["data"][0]["relativeTimeRange"]["from"] == seconds


def test_a_rule_uid_over_the_limit_is_refused():
    with pytest.raises(ValueError, match="41 bytes"):
        generate.span_rules("oke-utilities", "x" * 14, "s", "T", "daily", "1h")


def test_the_yaml_has_no_anchors_and_loads_back_to_the_rules():
    rules = generate.span_rules(*RULE_ARGS)
    text = generate.rules_yaml(rules)
    assert "&id" not in text and "*id" not in text
    assert yaml.safe_load(text) == rules


def test_the_dashboard_has_no_refresh_and_its_rows_fill_the_grid():
    dashboard = generate.scheduled_dashboard("oke-jwks-publisher", "JWKS Publisher", "jwks-publisher", "jwks_publisher.run",
                                             "every 10 minutes", "Health of it.")
    assert dashboard["refresh"] == "" and dashboard["uid"] == "oke-jwks-publisher"
    assert [panel["id"] for panel in dashboard["panels"]] == [1, 2, 3, 4, 5]
    assert layout.check_grid("d.json", dashboard) == ([], [])


def test_a_dashboard_uid_over_the_limit_is_refused():
    with pytest.raises(ValueError, match="41 bytes"):
        generate.scheduled_dashboard("x" * 41, "T", "s", "r", "daily", "")


def write_repo(tmp_path):
    """A repo whose observability/ holds what the generators print and whose manifest declares the service and span."""
    (tmp_path / "telemetry.yaml").write_text("service: jwks-publisher\nspans:\n  jwks_publisher.run: {}\n", encoding="utf-8")
    folder = tmp_path / "observability"
    (folder / "dashboards").mkdir(parents=True)
    (folder / "alerts").mkdir()
    (folder / "lint.yaml").write_text("span_metrics: {enabled: true}\n", encoding="utf-8")
    group = {"apiVersion": "grafana.integreatly.org/v1beta1", "kind": "GrafanaAlertRuleGroup", "metadata": {"name": "g"},
             "spec": {"rules": generate.span_rules(*RULE_ARGS)}}
    (folder / "alerts" / "g.yaml").write_text(yaml.safe_dump(group), encoding="utf-8")
    (folder / "dashboards" / "d.json").write_text(json.dumps(generate.scheduled_dashboard(
        "oke-jwks-publisher", "JWKS Publisher", "jwks-publisher", "jwks_publisher.run", "every 10 minutes", "")), encoding="utf-8")


def test_what_is_generated_passes_check(tmp_path, capsys):
    write_repo(tmp_path)
    assert cli.main(["check", str(tmp_path)]) == 0
    out = capsys.readouterr().out
    assert "FAIL" not in out and "warning" not in out
    assert len(queries.read(tmp_path)) == 2 + 4 + 1 + 1  # two rule queries, four dashboard queries, the table, the logs panel


def test_generate_rules_prints_the_yaml(capsys):
    assert cli.main(["generate-rules", "--prefix", "p", "--name", "n", "--service", "s", "--title", "T", "--cadence", "daily",
                     "--absent-window", "36h"]) == 0
    rules = yaml.safe_load(capsys.readouterr().out)
    assert [rule["uid"] for rule in rules] == ["p-n-span-success", "p-n-spans-absent"]


def test_generate_dashboard_prints_the_json(capsys):
    assert cli.main(["generate-dashboard", "--uid", "d", "--title", "T", "--service", "s", "--run-span", "r", "--cadence", "daily"]) == 0
    assert json.loads(capsys.readouterr().out)["uid"] == "d"


def test_a_bad_window_or_uid_is_exit_2_with_the_reason(capsys):
    assert cli.main(["generate-rules", "--prefix", "p", "--name", "n", "--service", "s", "--title", "T", "--cadence", "daily",
                     "--absent-window", "soon"]) == 2
    assert "error: 'soon' is not a duration" in capsys.readouterr().err
    assert cli.main(["generate-dashboard", "--uid", "x" * 41, "--title", "T", "--service", "s", "--run-span", "r", "--cadence", "daily"]) == 2
    assert "41 bytes" in capsys.readouterr().err
