"""Checks of the files themselves rather than of the queries in them: uid lengths, library panels and the dashboard grid.

These are mechanical mistakes that render and apply cleanly until Grafana or Flux sees them:

* A ``GrafanaAlertRuleGroup`` rule ``uid`` and a dashboard ``uid`` are limited to 40 bytes. One byte over and the
  Operator rejects the whole group, so nothing in the folder is applied.
* A library panel file is read by the Operator as the panel itself, and Grafana names the library panel from the
  model's ``name`` (not its ``title``): without one it is stored as ``%!s(<nil>)``, and a dashboard cannot refer to it
  by name. A dashboard panel that embeds one needs both the ``uid`` and the ``name``.
* Grafana's dashboard grid is 24 columns wide. A row of panels that overlap, leave a gap or stop short of 24 columns
  leaves a hole in the dashboard.

Each function takes a parsed file and returns ``(errors, warnings)``.
"""
import json
from pathlib import Path

import yaml

from observability_lint.queries import ALERT_GROUP_KIND, panels as walk_panels

UID_LIMIT = 40
GRID_WIDTH = 24
# A row of n equal panels, for the hint on a row that does not fill the grid.
_EQUAL_WIDTHS = {2: 12, 3: 8, 4: 6}


def _uid_problem(where: str, uid) -> list:
    if isinstance(uid, str) and len(uid.encode("utf-8")) > UID_LIMIT:
        return [f"{where}: uid '{uid}' is {len(uid.encode('utf-8'))} bytes; the limit is {UID_LIMIT}"]
    return []


def check_dashboard_uid(source: str, dashboard: dict) -> tuple[list, list]:
    """A dashboard's ``uid`` may be at most 40 bytes."""
    return _uid_problem(source, dashboard.get("uid")), []


def check_library_panel(source: str, model: dict) -> tuple[list, list]:
    """A library panel model needs a ``name`` (the library panel's name) and a ``type`` (the panel's kind)."""
    errors = []
    if not isinstance(model.get("name"), str) or not model["name"].strip():
        errors.append(f"{source}: library panel has no name; the Operator takes it from the model's name, not its title")
    if not model.get("type"):
        errors.append(f"{source}: library panel has no type")
    return errors, []


def check_library_references(source: str, dashboard: dict) -> tuple[list, list]:
    """A dashboard panel that embeds a library panel names it by ``uid`` and ``name``."""
    errors = []
    for panel in walk_panels(dashboard.get("panels", [])):
        if "libraryPanel" in panel:
            reference = panel["libraryPanel"] if isinstance(panel["libraryPanel"], dict) else {}
            missing = [key for key in ("uid", "name") if not reference.get(key)]
            if missing:
                errors.append(f"{source}: panel '{panel.get('title', panel.get('id', '?'))}' embeds a library panel without its {' and '.join(missing)}")
    return errors, []


def check_rule_uids(source: str, document: dict) -> tuple[list, list]:
    """The ``uid`` of every rule of a ``GrafanaAlertRuleGroup`` may be at most 40 bytes."""
    if document.get("kind") != ALERT_GROUP_KIND:
        return [], []
    errors = []
    for rule in document.get("spec", {}).get("rules", []):
        errors += _uid_problem(f"{source}: rule '{rule.get('title', '?')}'", rule.get("uid"))
    return errors, []


LINK_UID, LINK_PANEL = "__dashboardUid__", "__panelId__"


def check_rule_links(source: str, document: dict, dashboards: dict) -> tuple[list, list]:
    """A rule's link to a dashboard panel must name both halves, and the panel must exist.

    Grafana refuses a rule with only one of ``__dashboardUid__`` and ``__panelId__``, which stops the whole group
    (an error). A link to a dashboard of this repo whose panel id is not there is an error as well: the rule would open
    a dashboard with nothing highlighted. A link to a dashboard that is not in this repo (an older dashboard elsewhere)
    is only a warning, since it may be right. ``dashboards`` maps each dashboard uid of ``observability/dashboards`` to its panel ids.
    """
    if document.get("kind") != ALERT_GROUP_KIND:
        return [], []
    errors, warnings = [], []
    for rule in document.get("spec", {}).get("rules", []):
        notes = rule.get("annotations") or {}
        uid, panel = notes.get(LINK_UID), notes.get(LINK_PANEL)
        where = f"{source}: rule '{rule.get('title', '?')}'"
        if bool(uid) != bool(panel):
            errors.append(f"{where}: {LINK_UID} and {LINK_PANEL} must be set together, Grafana refuses one without the other")
        elif uid and uid not in dashboards:
            warnings.append(f"{where}: links to dashboard '{uid}', which is not in observability/dashboards")
        elif uid and str(panel) not in dashboards[uid]:
            errors.append(f"{where}: links to panel {panel} of dashboard '{uid}', which has no such panel")
    return errors, warnings


def _box(panel: dict):
    """``(x, y, w, h, title)`` of a panel with a usable ``gridPos``, else ``None``."""
    pos = panel.get("gridPos")
    if not isinstance(pos, dict) or panel.get("type") == "row":
        return None
    values = [pos.get(key) for key in ("x", "y", "w", "h")]
    if not all(isinstance(value, int) and not isinstance(value, bool) for value in values):
        return None
    return (*values, panel.get("title") or f"panel {panel.get('id', '?')}")


def _row_problems(boxes: list, y: int) -> tuple[list, list]:
    """Check the panels that start at ``y``, together with taller panels above that still occupy the row."""
    starting = [box for box in boxes if box[1] == y]
    occupying = sorted((box for box in boxes if box[1] == y or box[1] < y < box[1] + box[3]), key=lambda box: box[0])
    names = ", ".join(f"'{box[4]}'" for box in starting)
    errors, cursor = [], 0
    for x, _, width, _, title in occupying:
        if x < cursor:
            errors.append(f"row at y={y}: '{title}' overlaps the panel before it (x={x}, but that one runs to {cursor})")
        elif x > cursor:
            errors.append(f"row at y={y}: gap of {x - cursor} column(s) before '{title}' (x={x}, previous panel ends at {cursor})")
        cursor = max(cursor, x + width)
    if cursor > GRID_WIDTH:
        errors.append(f"row at y={y} runs to column {cursor}, past the {GRID_WIDTH}-column grid ({names})")
    if errors or cursor == GRID_WIDTH:
        return errors, []
    hint = f"; {len(occupying)} panels are {_EQUAL_WIDTHS[len(occupying)]} wide each" if len(occupying) in _EQUAL_WIDTHS else ""
    return [], [f"row at y={y} fills {cursor} of {GRID_WIDTH} columns ({names}){hint}"]


def _grid_problems(panels: list) -> tuple[list, list]:
    boxes = [box for box in map(_box, panels) if box]
    errors, warnings = [], []
    for y in sorted({box[1] for box in boxes}):
        row_errors, row_warnings = _row_problems(boxes, y)
        errors += row_errors
        warnings += row_warnings
    return errors, warnings


def check_grid(source: str, dashboard: dict) -> tuple[list, list]:
    """Panels that share a ``gridPos.y`` must sit side by side without overlap or gap and should fill 24 columns.

    Overlap and gaps are errors; a row that stops short is a warning, since a short row can be meant. The panels of a
    collapsed ``row`` panel are laid out on their own grid and are checked separately. A tall panel counts towards
    the rows it spans, so a stack beside it is not reported as a gap.
    """
    errors, warnings = [], []
    layouts = [("", dashboard.get("panels", []))]
    layouts += [(f"row '{panel.get('title', '?')}', ", panel["panels"]) for panel in walk_panels(dashboard.get("panels", []))
                if panel.get("type") == "row" and panel.get("panels")]
    for label, panels in layouts:
        found_errors, found_warnings = _grid_problems(panels)
        errors += [f"{source}: {label}{error}" for error in found_errors]
        warnings += [f"{source}: {label}{warning}" for warning in found_warnings]
    return errors, warnings


def read(root: Path, folder: Path = Path("observability")) -> tuple[list, list]:
    """Run the file checks over every dashboard, library panel and alert file under ``root``/``folder``."""
    folder = root / folder
    errors, warnings = [], []
    dashboards = {}
    for path in sorted((folder / "dashboards").glob("*.json")):
        dashboard = json.loads(path.read_text(encoding="utf-8"))
        dashboards[dashboard.get("uid")] = {str(panel.get("id")) for panel in walk_panels(dashboard.get("panels", []))}
        for check in (check_dashboard_uid, check_grid, check_library_references):
            found = check(path.name, dashboard)
            errors += found[0]
            warnings += found[1]
    for path in sorted((folder / "library-panels").glob("*.json")):
        found = check_library_panel(path.name, json.loads(path.read_text(encoding="utf-8")))
        errors += found[0]
        warnings += found[1]
    for path in sorted((folder / "alerts").glob("*.y*ml")):
        for document in yaml.safe_load_all(path.read_text(encoding="utf-8")):
            if isinstance(document, dict):
                for found in (check_rule_uids(path.name, document), check_rule_links(path.name, document, dashboards)):
                    errors += found[0]
                    warnings += found[1]
    return errors, warnings
