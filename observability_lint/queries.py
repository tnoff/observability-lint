"""Read every query out of a repo's ``observability/`` folder.

Two kinds of file are read, both as the repo keeps them:

* ``dashboards/*.json``: raw Grafana dashboard JSON. Queries are the ``targets`` of every panel (rows nest
  panels) and the ``query`` of every template variable.
* ``library-panels/*.json``: the model of a Grafana library panel as the Operator's ``GrafanaLibraryPanel`` takes it
  (a bare panel, with a ``name``). Its ``targets`` are read like a dashboard panel's.
* ``alerts/*.yaml``: ``GrafanaAlertRuleGroup`` custom resources of the Grafana Operator. Queries are the
  ``spec.rules[].data[]`` entries that are not server-side expressions (``datasourceUid: __expr__``).

Nothing here parses PromQL, LogQL or TraceQL; it only finds the text and says where it came from.
"""
import json
from pathlib import Path
from typing import Iterator, NamedTuple

import yaml

EXPRESSION_DATASOURCE = "__expr__"
ALERT_GROUP_KIND = "GrafanaAlertRuleGroup"
# The key a query's text sits under: PromQL and LogQL use ``expr``, a TraceQL query uses ``query``.
_TEXT_KEYS = ("expr", "query")


class Query(NamedTuple):
    """One query: where it is, which datasource runs it (``None``: not stated), its text, and its file's kind."""
    where: str
    datasource: str | None
    text: str
    kind: str = "dashboard"


def _datasource_uid(datasource) -> str | None:
    """A datasource reference is ``{"uid": ...}``, or sometimes the bare uid string."""
    if isinstance(datasource, dict):
        return datasource.get("uid")
    return datasource if isinstance(datasource, str) else None


def _text(model: dict) -> str | None:
    """The query text of a target or rule model, whichever key holds it."""
    for key in _TEXT_KEYS:
        if isinstance(model.get(key), str) and model[key].strip():
            return model[key]
    return None


def panels(items: list) -> Iterator[dict]:
    """Every panel, descending into collapsed rows."""
    for panel in items:
        yield panel
        yield from panels(panel.get("panels", []))


def _panel_queries(source: str, dashboard: dict) -> Iterator[Query]:
    for panel in panels(dashboard.get("panels", [])):
        title = panel.get("title") or f"panel {panel.get('id', '?')}"
        for target in panel.get("targets", []):
            text = _text(target)
            if text:
                uid = _datasource_uid(target.get("datasource")) or _datasource_uid(panel.get("datasource"))
                yield Query(f"{source}: {title} ({target.get('refId', '?')})", uid, text)


def _variable_queries(source: str, dashboard: dict) -> Iterator[Query]:
    for variable in dashboard.get("templating", {}).get("list", []):
        raw = variable.get("query")
        text = _text(raw) if isinstance(raw, dict) else _text(variable)
        if variable.get("type") == "query" and text:
            yield Query(f"{source}: variable ${variable.get('name', '?')}", _datasource_uid(variable.get("datasource")), text)


def dashboard_queries(path: Path) -> list[Query]:
    """The queries of the dashboard JSON at ``path``."""
    dashboard = json.loads(path.read_text(encoding="utf-8"))
    return [*_panel_queries(path.name, dashboard), *_variable_queries(path.name, dashboard)]


def library_panel_queries(path: Path) -> list[Query]:
    """The queries of the library panel model at ``path``."""
    return list(_panel_queries(path.name, {"panels": [json.loads(path.read_text(encoding="utf-8"))]}))


def _rule_queries(source: str, rule: dict) -> Iterator[Query]:
    for entry in rule.get("data", []):
        uid = entry.get("datasourceUid")
        text = _text(entry.get("model", {}))
        if uid != EXPRESSION_DATASOURCE and text:
            yield Query(f"{source}: rule '{rule.get('title', '?')}' ({entry.get('refId', '?')})", uid, text, "alert")


def alert_queries(path: Path) -> list[Query]:
    """The queries of every ``GrafanaAlertRuleGroup`` in the YAML file at ``path`` (it may hold several documents)."""
    found = []
    for document in yaml.safe_load_all(path.read_text(encoding="utf-8")):
        if isinstance(document, dict) and document.get("kind") == ALERT_GROUP_KIND:
            for rule in document.get("spec", {}).get("rules", []):
                found += _rule_queries(path.name, rule)
    return found


def read(root: Path, folder: Path = Path("observability")) -> list[Query]:
    """Every query under ``root``/``folder``: dashboards, library panels, then alerts, files in name order."""
    folder = root / folder
    queries = []
    for path in sorted((folder / "dashboards").glob("*.json")):
        queries += dashboard_queries(path)
    for path in sorted((folder / "library-panels").glob("*.json")):
        queries += library_panel_queries(path)
    for path in sorted((folder / "alerts").glob("*.y*ml")):
        queries += alert_queries(path)
    return queries
