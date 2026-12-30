"""The opt-in catalog check: what this repo's alert rules and manifests say about the catalog, against its own
``catalog-info.yaml``.

A repo turns it on with ``catalog: {enabled: true}`` in ``observability/lint.yaml``. It reads only what the repo can
prove: its own file, never the Backstage API. A rule or manifest that names a Component this repo's file does not
define is not judged here; the cluster-wide check, which reads the whole catalog, does that.

Every finding is a string. ``catalog.level`` in ``lint.yaml`` says whether the CLI reports them as warnings (the
default, so a repo can adopt the check and see what it finds first) or as failures.

* A Component of the file lacks a ``type``, ``system``, ``owner`` or ``lifecycle``.
* A rule has no ``system`` or no ``component`` label. A label that is a template (``{{ ... }}``) is not judged.
* A rule's ``component`` is a library: a library has no workload to alert on, name the Component that runs it.
* A rule's ``component`` is in this file, and its ``system`` is not the rule's ``system`` label.
* A rule's ``folderRef`` is not ``system-<system label>``, the Grafana folder of the system.
* A manifest's ``component`` is not a Component of this file.
"""
from pathlib import Path

import yaml

from observability_lint.queries import ALERT_GROUP_KIND

_REQUIRED = ("type", "system", "owner", "lifecycle")
_LIBRARY = "library"


def _literal(value) -> str | None:
    """A label value that is plain text; ``None`` when it is missing or a template."""
    return value if isinstance(value, str) and value and "{{" not in value else None


def read(path: Path) -> dict | None:
    """The Components of the catalog file at ``path`` by name, each its ``spec`` (and ``None`` when there is no file)."""
    if not path.is_file():
        return None
    components = {}
    for document in yaml.safe_load_all(path.read_text(encoding="utf-8")):
        if isinstance(document, dict) and document.get("kind") == "Component":
            components[(document.get("metadata") or {}).get("name")] = document.get("spec") or {}
    return components


def _entity_findings(components: dict) -> list:
    return [f"component '{name}' has no spec.{key}" for name, spec in components.items() for key in _REQUIRED if not spec.get(key)]


def _runs(components: dict, library: str) -> list:
    """The Components of the file that depend on ``library``: the ones that run it."""
    return sorted(name for name, spec in components.items() if f"component:{library}" in (spec.get("dependsOn") or []))


def _rule_findings(where: str, folder, labels: dict, components: dict) -> list:
    system, component = _literal(labels.get("system")), _literal(labels.get("component"))
    findings = [f"{where}: no {key} label" for key in ("system", "component") if key not in labels]
    spec = components.get(component) if component else None
    if spec is not None and spec.get("type") == _LIBRARY:
        runs = _runs(components, component)
        findings.append(f"{where}: component '{component}' is a library, which has no workload to alert on"
                        + (f"; name {', '.join(runs)}" if runs else ""))
    elif spec is not None and system and spec.get("system") != system:
        findings.append(f"{where}: component '{component}' belongs to system '{spec.get('system')}', not '{system}'")
    if system and _literal(folder) and folder != f"system-{system}":
        findings.append(f"{where}: system '{system}' alerts belong in folder 'system-{system}', not '{folder}'")
    return findings


def _alert_findings(root: Path, folder: Path, components: dict) -> list:
    findings = []
    for path in sorted((root / folder / "alerts").glob("*.y*ml")):
        for document in yaml.safe_load_all(path.read_text(encoding="utf-8")):
            if not isinstance(document, dict) or document.get("kind") != ALERT_GROUP_KIND:
                continue
            spec = document.get("spec") or {}
            for rule in spec.get("rules") or []:
                findings += _rule_findings(f"{path.name}: rule '{rule.get('title', '?')}'", spec.get("folderRef"),
                                           rule.get("labels") or {}, components)
    return findings


def _manifest_findings(manifests: list, components: dict) -> list:
    return [f"telemetry.yaml: component '{manifest['component']}' is not a component of the catalog file"
            for manifest in manifests if manifest.get("component") and manifest["component"] not in components]


def check(root: Path, folder: Path, settings, manifests: list) -> list:
    """Every finding for the repo at ``root``: ``settings`` is the ``config.Catalog``, ``manifests`` the loaded manifests."""
    components = read(root / settings.file)
    if components is None:
        return [f"catalog is enabled but {settings.file} does not exist under {root}"]
    return _entity_findings(components) + _alert_findings(root, folder, components) + _manifest_findings(manifests, components)
