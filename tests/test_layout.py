"""Uid lengths and the dashboard grid."""
import json
from pathlib import Path

import yaml

from observability_lint import layout

LONG = "x" * 41


def panel(x, y, w, h=4, title="P", **extra):
    return {"title": title, "gridPos": {"x": x, "y": y, "w": w, "h": h}, **extra}


def grid(*panels, source="d.json"):
    return layout.check_grid(source, {"panels": list(panels)})


def test_a_dashboard_uid_over_40_bytes_is_an_error():
    assert layout.check_dashboard_uid("d.json", {"uid": "x" * 40}) == ([], [])
    assert layout.check_dashboard_uid("d.json", {}) == ([], [])
    errors, _ = layout.check_dashboard_uid("d.json", {"uid": LONG})
    assert errors == [f"d.json: uid '{LONG}' is 41 bytes; the limit is 40"]


def test_the_limit_counts_bytes_not_characters():
    assert layout.check_dashboard_uid("d.json", {"uid": "é" * 21})[0]


def test_a_rule_uid_over_40_bytes_is_an_error():
    group = {"kind": "GrafanaAlertRuleGroup", "spec": {"rules": [{"title": "Ok", "uid": "short"}, {"title": "Bad", "uid": LONG}, {}]}}
    assert layout.check_rule_uids("a.yaml", group)[0] == [f"a.yaml: rule 'Bad': uid '{LONG}' is 41 bytes; the limit is 40"]
    assert layout.check_rule_uids("a.yaml", {"kind": "ConfigMap", "spec": {"rules": [{"uid": LONG}]}}) == ([], [])


def test_full_rows_pass():
    assert grid(panel(0, 0, 12), panel(12, 0, 12), panel(0, 4, 24)) == ([], [])


def test_a_row_that_stops_short_is_a_warning_with_a_hint():
    errors, warnings = grid(panel(0, 0, 6, title="A"), panel(6, 0, 6, title="B"), panel(12, 0, 6, title="C"))
    assert errors == []
    assert warnings == ["d.json: row at y=0 fills 18 of 24 columns ('A', 'B', 'C'); 3 panels are 8 wide each"]
    assert grid(panel(0, 0, 12, title="Only"))[1] == ["d.json: row at y=0 fills 12 of 24 columns ('Only')"]


def test_overlapping_panels_and_gaps_are_errors():
    errors, warnings = grid(panel(0, 0, 14, title="A"), panel(12, 0, 12, title="B"))
    assert errors == ["d.json: row at y=0: 'B' overlaps the panel before it (x=12, but that one runs to 14)"]
    assert warnings == []
    errors, warnings = grid(panel(0, 0, 6, title="A"), panel(8, 0, 16, title="B"))
    assert errors == ["d.json: row at y=0: gap of 2 column(s) before 'B' (x=8, previous panel ends at 6)"]
    assert warnings == []
    assert grid(panel(4, 0, 20, title="A"))[0] == ["d.json: row at y=0: gap of 4 column(s) before 'A' (x=4, previous panel ends at 0)"]


def test_a_row_past_the_grid_is_an_error():
    assert grid(panel(0, 0, 20, title="A"), panel(20, 0, 8, title="B"))[0] == [
        "d.json: row at y=0 runs to column 28, past the 24-column grid ('A', 'B')"]


def test_a_stack_beside_a_tall_panel_is_not_a_gap():
    assert grid(panel(0, 0, 12, h=8), panel(12, 0, 12), panel(12, 4, 12)) == ([], [])


def test_row_panels_and_panels_without_a_grid_position_are_skipped():
    row = {"type": "row", "title": "R", "gridPos": {"x": 0, "y": 0, "w": 24, "h": 1}}
    assert grid(row, {"title": "no pos"}, {"gridPos": {"x": "0", "y": 0, "w": 24, "h": 1}}, {"gridPos": {"x": True, "y": 0, "w": 24, "h": 1}}) == ([], [])
    assert grid({"id": 7, "gridPos": {"x": 0, "y": 0, "w": 12, "h": 1}})[1] == ["d.json: row at y=0 fills 12 of 24 columns ('panel 7')"]


def test_a_collapsed_row_is_checked_on_its_own_grid():
    inner = {"type": "row", "title": "Details", "collapsed": True, "gridPos": {"x": 0, "y": 5, "w": 24, "h": 1},
             "panels": [panel(0, 6, 8, title="A"), panel(8, 6, 8, title="B")]}
    errors, warnings = layout.check_grid("d.json", {"panels": [panel(0, 0, 24), inner]})
    assert errors == []
    assert warnings == ["d.json: row 'Details', row at y=6 fills 16 of 24 columns ('A', 'B'); 2 panels are 12 wide each"]


def test_read_checks_every_file(tmp_path):
    folder = tmp_path / "observability"
    (folder / "dashboards").mkdir(parents=True)
    (folder / "alerts").mkdir()
    (folder / "dashboards" / "d.json").write_text(json.dumps({"uid": LONG, "panels": [panel(0, 0, 12)]}), encoding="utf-8")
    (folder / "alerts" / "a.yaml").write_text(
        yaml.safe_dump_all([{"kind": "GrafanaAlertRuleGroup", "spec": {"rules": [{"title": "R", "uid": LONG}]}}, "text"]), encoding="utf-8")
    errors, warnings = layout.read(tmp_path)
    assert len(errors) == 2
    assert warnings == ["d.json: row at y=0 fills 12 of 24 columns ('P')"]
    assert layout.read(tmp_path / "missing") == ([], [])


DASHBOARDS = {"d": {"1", "4"}}


def links(*annotations, kind="GrafanaAlertRuleGroup"):
    rules = [{"title": f"R{number}", "annotations": note} for number, note in enumerate(annotations)]
    return layout.check_rule_links("a.yaml", {"kind": kind, "spec": {"rules": rules}}, DASHBOARDS)


def test_a_link_to_a_panel_that_exists_is_fine_and_so_is_no_link():
    assert links({"__dashboardUid__": "d", "__panelId__": "4"}, {"summary": "no link"}, {}) == ([], [])
    assert layout.check_rule_links("a.yaml", {"kind": "GrafanaAlertRuleGroup", "spec": {"rules": [{"title": "R"}]}}, DASHBOARDS) == ([], [])
    assert links({"__dashboardUid__": "d", "__panelId__": "4"}, kind="ConfigMap") == ([], [])


def test_one_half_of_a_link_is_an_error():
    errors, _ = links({"__dashboardUid__": "d"}, {"__panelId__": "1"})
    assert errors == ["a.yaml: rule 'R0': __dashboardUid__ and __panelId__ must be set together, Grafana refuses one without the other",
                      "a.yaml: rule 'R1': __dashboardUid__ and __panelId__ must be set together, Grafana refuses one without the other"]


def test_a_link_to_a_missing_panel_is_an_error_and_to_another_repos_dashboard_a_warning():
    errors, warnings = links({"__dashboardUid__": "d", "__panelId__": "9"}, {"__dashboardUid__": "elsewhere", "__panelId__": "1"})
    assert errors == ["a.yaml: rule 'R0': links to panel 9 of dashboard 'd', which has no such panel"]
    assert warnings == ["a.yaml: rule 'R1': links to dashboard 'elsewhere', which is not in observability/dashboards"]


def test_read_checks_the_links_against_the_dashboards_of_the_folder(tmp_path):
    folder = tmp_path / "observability"
    (folder / "dashboards").mkdir(parents=True)
    (folder / "alerts").mkdir()
    (folder / "dashboards" / "d.json").write_text(json.dumps({"uid": "d", "panels": [
        {"id": 1, "title": "A", "gridPos": {"x": 0, "y": 0, "w": 24, "h": 4}},
        {"id": 2, "type": "row", "title": "Row", "collapsed": True, "gridPos": {"x": 0, "y": 4, "w": 24, "h": 1}, "panels": [{"id": 7, "title": "Nested"}]}]}),
        encoding="utf-8")
    (folder / "alerts" / "a.yaml").write_text(yaml.safe_dump({"kind": "GrafanaAlertRuleGroup", "spec": {"rules": [
        {"title": "Good", "uid": "g", "annotations": {"__dashboardUid__": "d", "__panelId__": "7"}},
        {"title": "Bad", "uid": "b", "annotations": {"__dashboardUid__": "d", "__panelId__": "3"}}]}}), encoding="utf-8")
    errors, _ = layout.read(tmp_path)
    assert errors == ["a.yaml: rule 'Bad': links to panel 3 of dashboard 'd', which has no such panel"]


def test_read_takes_another_folder(tmp_path):
    folder = tmp_path / "observability" / "platform"
    (folder / "dashboards").mkdir(parents=True)
    (folder / "dashboards" / "d.json").write_text(json.dumps({"uid": LONG, "panels": []}), encoding="utf-8")
    assert len(layout.read(tmp_path, Path("observability/platform"))[0]) == 1
    assert layout.read(tmp_path) == ([], [])
