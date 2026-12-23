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


WEB = ("eastbay", "East Bay", "eastbay", "Health of the site.")


def test_the_web_dashboard_has_no_refresh_a_week_of_history_and_rows_that_fill_the_grid():
    dashboard = generate.web_dashboard(*WEB)
    assert dashboard["refresh"] == "" and dashboard["time"]["from"] == "now-7d" and dashboard["tags"] == ["eastbay"]
    assert [panel["id"] for panel in dashboard["panels"]] == list(range(1, 11))
    assert layout.check_grid("d.json", dashboard) == ([], [])


def test_a_request_is_a_server_span_and_a_success_is_a_status_under_500():
    stat = generate.web_dashboard(*WEB)["panels"][0]
    expr = stat["targets"][0]["expr"]
    assert expr == ('sum(increase(traces_span_metrics_calls{service_name="eastbay", span_kind="SPAN_KIND_SERVER", http_status_code!~"5.."}[$__range])) / '
                    'sum(increase(traces_span_metrics_calls{service_name="eastbay", span_kind="SPAN_KIND_SERVER"}[$__range]))')
    assert stat["fieldConfig"]["defaults"]["unit"] == "percentunit"


def test_each_client_span_gets_a_row_of_calls_errors_and_duration_and_the_rows_below_move_down():
    plain = generate.web_dashboard(*WEB)
    dashboard = generate.web_dashboard(*WEB, client_spans=("eastbay.smtp.send", "eastbay.other"))
    titles = [panel["title"] for panel in dashboard["panels"]]
    assert "eastbay.smtp.send: calls and errors" in titles and "eastbay.other: duration (p50 / p95)" in titles
    assert len(dashboard["panels"]) == len(plain["panels"]) + 4
    assert [panel["gridPos"]["y"] for panel in dashboard["panels"] if panel["title"] == "Error Spans"] == [38]
    assert layout.check_grid("d.json", dashboard) == ([], [])


def test_the_web_dashboard_passes_check_with_a_manifest_that_declares_the_client_span(tmp_path, capsys):
    (tmp_path / "telemetry.yaml").write_text("service: eastbay\nspans:\n  eastbay.smtp.send: {kind: client}\n", encoding="utf-8")
    (tmp_path / "observability" / "dashboards").mkdir(parents=True)
    (tmp_path / "observability" / "lint.yaml").write_text("span_metrics: {enabled: true, extra_labels: [http_status_code]}\n", encoding="utf-8")
    (tmp_path / "observability" / "dashboards" / "d.json").write_text(
        json.dumps(generate.web_dashboard(*WEB, client_spans=("eastbay.smtp.send",))), encoding="utf-8")
    assert cli.main(["check", str(tmp_path)]) == 0
    assert "FAIL" not in capsys.readouterr().out


def test_a_web_dashboard_uid_over_the_limit_is_refused():
    with pytest.raises(ValueError, match="41 bytes"):
        generate.web_dashboard("x" * 41, "T", "s", "")


def test_generate_dashboard_kind_web_prints_the_json_and_takes_client_spans(capsys):
    assert cli.main(["generate-dashboard", "--kind", "web", "--uid", "d", "--title", "T", "--service", "s",
                     "--client-span", "s.smtp", "--client-span", "s.other"]) == 0
    titles = [panel["title"] for panel in json.loads(capsys.readouterr().out)["panels"]]
    assert "s.smtp: calls and errors" in titles and "s.other: calls and errors" in titles


@pytest.mark.parametrize("flags,message", [
    (["--kind", "web", "--run-span", "r"], "--run-span and --cadence are for --kind scheduled"),
    (["--kind", "web", "--cadence", "daily"], "--run-span and --cadence are for --kind scheduled"),
    (["--run-span", "r"], "--kind scheduled needs --run-span and --cadence"),
    ([], "--kind scheduled needs --run-span and --cadence"),
    (["--run-span", "r", "--cadence", "daily", "--client-span", "x"], "--client-span and --edge-span are for --kind web"),
    (["--run-span", "r", "--cadence", "daily", "--edge-span", "ingress x"], "--client-span and --edge-span are for --kind web"),
])
def test_flags_for_the_other_kind_are_exit_2_with_the_reason(flags, message, capsys):
    assert cli.main(["generate-dashboard", "--uid", "d", "--title", "T", "--service", "s", *flags]) == 2
    assert message in capsys.readouterr().err


EDGE = 'service_name="ingress-nginx", span_name="ingress eastbay"'


def test_an_edge_span_adds_a_row_after_the_client_spans_and_before_the_error_table():
    plain = generate.web_dashboard(*WEB, client_spans=("eastbay.smtp.send",))
    dashboard = generate.web_dashboard(*WEB, client_spans=("eastbay.smtp.send",), edge_span="ingress eastbay")
    panels = {panel["title"]: panel for panel in dashboard["panels"]}
    assert len(dashboard["panels"]) == len(plain["panels"]) + 7
    assert panels["Edge (ingress-nginx)"]["type"] == "row" and panels["Edge (ingress-nginx)"]["gridPos"] == {"x": 0, "y": 30, "w": 24, "h": 1}
    assert [panels[title]["gridPos"]["y"] for title in ("Edge success rate", "Edge requests by status", "Error Spans")] == [31, 37, 45]
    assert [panel["id"] for panel in dashboard["panels"]] == list(range(1, 20))
    assert layout.check_grid("d.json", dashboard) == ([], [])
    assert panels["Edge success rate"]["targets"][0]["expr"] == (
        f'sum(increase(traces_span_metrics_calls{{{EDGE}, http_status_code!~"5.."}}[$__range])) / '
        f'sum(increase(traces_span_metrics_calls{{{EDGE}}}[$__range]))')
    assert panels["Edge 5xx"]["targets"][0]["expr"] == f'sum(increase(traces_span_metrics_calls{{{EDGE}, http_status_code=~"5.."}}[$__range])) or vector(0)'
    assert "traces_span_metrics_duration_bucket{" + EDGE + "}" in panels["Edge duration (p50 / p95)"]["targets"][1]["expr"]


def test_the_edge_row_is_off_by_default_and_the_edge_service_can_be_named():
    assert not any("Edge" in panel["title"] for panel in generate.web_dashboard(*WEB)["panels"])
    dashboard = generate.web_dashboard(*WEB, edge_span="gw app", edge_service="gateway")
    assert dashboard["panels"][8]["title"] == "Edge (gateway)"
    assert 'service_name="gateway", span_name="gw app"' in dashboard["panels"][9]["targets"][0]["expr"]


def test_the_edge_row_passes_check_only_when_lint_yaml_declares_the_external_span(tmp_path, capsys):
    (tmp_path / "telemetry.yaml").write_text("service: eastbay\nspans:\n  GET /: {kind: server}\n", encoding="utf-8")
    (tmp_path / "observability" / "dashboards").mkdir(parents=True)
    (tmp_path / "observability" / "dashboards" / "d.json").write_text(
        json.dumps(generate.web_dashboard(*WEB, edge_span="ingress eastbay")), encoding="utf-8")
    lint_yaml = tmp_path / "observability" / "lint.yaml"
    lint_yaml.write_text("span_metrics: {enabled: true, extra_labels: [http_status_code]}\n", encoding="utf-8")
    assert cli.main(["check", str(tmp_path)]) == 1
    capsys.readouterr()
    lint_yaml.write_text("span_metrics: {enabled: true, extra_labels: [http_status_code]}\nexternal_spans:\n  ingress-nginx: [ingress eastbay]\n",
                         encoding="utf-8")
    assert cli.main(["check", str(tmp_path)]) == 0
    assert "FAIL" not in capsys.readouterr().out


def test_generate_dashboard_takes_an_edge_span_and_an_edge_service(capsys):
    assert cli.main(["generate-dashboard", "--kind", "web", "--uid", "d", "--title", "T", "--service", "s",
                     "--edge-span", "ingress s"]) == 0
    assert "Edge (ingress-nginx)" in [panel["title"] for panel in json.loads(capsys.readouterr().out)["panels"]]
    assert cli.main(["generate-dashboard", "--kind", "web", "--uid", "d", "--title", "T", "--service", "s",
                     "--edge-span", "ingress s", "--edge-service", "gateway"]) == 0
    assert "Edge (gateway)" in [panel["title"] for panel in json.loads(capsys.readouterr().out)["panels"]]


def test_without_a_latency_threshold_there_are_two_rules_and_with_one_there_are_three():
    assert len(generate.span_rules(*RULE_ARGS)) == 2
    assert [rule["uid"] for rule in generate.span_rules(*RULE_ARGS, latency_threshold="1s")][2] == "oke-utilities-jwks-span-latency"


def test_the_latency_rule_reads_the_p95_of_server_spans_over_the_window_and_fires_above_the_threshold_in_milliseconds():
    latency = generate.span_rules(*RULE_ARGS, success_window="1h", latency_threshold="10s")[2]
    selector = 'service_name="jwks-publisher", span_kind="SPAN_KIND_SERVER"'
    assert latency["title"] == "JWKS Publisher Latency High"
    assert latency["data"][0]["model"]["expr"] == (
        f"histogram_quantile(0.95, sum by (le) (increase(traces_span_metrics_duration_bucket{{{selector}}}[1h]))) "
        f"and (sum(increase(traces_span_metrics_duration_count{{{selector}}}[1h])) >= 10)")
    assert latency["data"][0]["relativeTimeRange"]["from"] == 3600
    assert latency["data"][1]["model"]["conditions"][0]["evaluator"] == {"type": "gt", "params": [10000]}
    assert latency["noDataState"] == "OK" and "over 10s for the last 1h" in latency["annotations"]["description"]


def test_a_latency_span_measures_that_span_and_not_the_server_spans():
    latency = generate.span_rules(*RULE_ARGS, latency_threshold="2s", latency_span="jwks_publisher.run")[2]
    expr = latency["data"][0]["model"]["expr"]
    assert 'span_name="jwks_publisher.run"' in expr and "SPAN_KIND_SERVER" not in expr
    assert "jwks_publisher.run spans" in latency["annotations"]["description"]


@pytest.mark.parametrize("kwargs,message", [
    ({"latency_threshold": "20s"}, "over 15s"),
    ({"latency_threshold": "soon"}, "is not a duration"),
    ({"latency_span": "x"}, "--latency-span needs --latency-threshold"),
])
def test_a_latency_threshold_that_cannot_fire_or_a_span_without_one_is_refused(kwargs, message):
    with pytest.raises(ValueError, match=message):
        generate.span_rules(*RULE_ARGS, **kwargs)


def test_generate_rules_takes_a_latency_threshold_and_span(capsys):
    base = ["generate-rules", "--prefix", "p", "--name", "n", "--service", "s", "--title", "T", "--cadence", "daily", "--absent-window", "36h"]
    assert cli.main([*base, "--latency-threshold", "5s", "--latency-span", "s.run"]) == 0
    rules = yaml.safe_load(capsys.readouterr().out)
    assert [rule["uid"] for rule in rules][2] == "p-n-span-latency"
    assert cli.main([*base, "--latency-span", "s.run"]) == 2
    assert "--latency-span needs --latency-threshold" in capsys.readouterr().err


def test_the_latency_rule_passes_check(tmp_path, capsys):
    write_repo(tmp_path)
    group = {"apiVersion": "grafana.integreatly.org/v1beta1", "kind": "GrafanaAlertRuleGroup", "metadata": {"name": "g"},
             "spec": {"rules": generate.span_rules(*RULE_ARGS, latency_threshold="5s", latency_span="jwks_publisher.run")}}
    (tmp_path / "observability" / "alerts" / "g.yaml").write_text(yaml.safe_dump(group), encoding="utf-8")
    assert cli.main(["check", str(tmp_path)]) == 0
    out = capsys.readouterr().out
    assert "FAIL" not in out and "warning" not in out


def test_without_a_dashboard_the_rules_carry_no_link():
    assert all("__dashboardUid__" not in rule["annotations"] for rule in generate.span_rules(*RULE_ARGS, latency_threshold="1s"))


@pytest.mark.parametrize("kind, success, absent, latency", [("web", 1, 5, 7), ("scheduled", 1, 2, 2)])
def test_a_dashboard_uid_links_each_rule_to_a_panel_of_it(kind, success, absent, latency):
    rules = generate.span_rules(*RULE_ARGS, latency_threshold="1s", dashboard_uid="oke-jwks-publisher", dashboard_kind=kind)
    links = [(rule["annotations"]["__dashboardUid__"], rule["annotations"]["__panelId__"]) for rule in rules]
    assert links == [("oke-jwks-publisher", str(number)) for number in (success, absent, latency)]


def test_the_linked_panels_are_the_ones_the_generated_dashboards_have_at_those_ids():
    """The ids in LINK_PANELS are positions, so a reordered dashboard would silently point the rules at another panel."""
    titles = {"web": {panel["id"]: panel["title"] for panel in generate.web_dashboard("shop", "Shop", "shop", "")["panels"]},
              "scheduled": {panel["id"]: panel["title"] for panel in generate.scheduled_dashboard("job", "Job", "job", "job.run", "daily", "")["panels"]}}
    assert {kind: {rule: titles[kind][number] for rule, number in ids.items()} for kind, ids in generate.LINK_PANELS.items()} == {
        "web": {"success": "Request success rate", "absent": "Requests by route", "latency": "Request duration (p50 / p95)"},
        "scheduled": {"success": "Span success rate", "absent": "Run duration (p50 / p95)", "latency": "Run duration (p50 / p95)"}}


def test_a_bad_dashboard_kind_or_a_long_dashboard_uid_is_refused():
    with pytest.raises(ValueError, match="not one of web, scheduled"):
        generate.span_rules(*RULE_ARGS, dashboard_uid="d", dashboard_kind="mobile")
    with pytest.raises(ValueError, match="dashboard uid .* is 41 bytes"):
        generate.span_rules(*RULE_ARGS, dashboard_uid="x" * 41)


def test_generate_rules_takes_the_dashboard_on_the_command_line(capsys):
    assert cli.main(["generate-rules", "--prefix", "p", "--name", "n", "--service", "s", "--title", "T", "--cadence", "daily",
                     "--absent-window", "2d", "--dashboard-uid", "dash", "--dashboard-kind", "web"]) == 0
    rules = yaml.safe_load(capsys.readouterr().out)
    assert [rule["annotations"]["__panelId__"] for rule in rules] == ["1", "5"]
