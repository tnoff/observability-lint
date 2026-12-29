"""Find and read the ``telemetry.yaml`` manifests of a repo.

A manifest is read as plain YAML: the pytest plugin that writes it (otel-contract) has already checked it on
every test run, and a hand-written one (``source: manual``) is what the live reconcile checks later. Nothing
here imports otel-contract.
"""
from pathlib import Path

import yaml

MANIFEST = "telemetry.yaml"
SECTIONS = ("metrics", "spans", "logs")
# Directories that can hold a copy of a manifest that is not this repo's own.
_SKIP = {".git", "node_modules", "venv", ".venv", ".tox", "site-packages"}


def find(root: Path) -> list[Path]:
    """Every ``telemetry.yaml`` under ``root``, sorted, skipping virtualenvs and vendored trees."""
    return sorted(path for path in root.rglob(MANIFEST) if not _SKIP & set(path.relative_to(root).parts))


def load(path: Path) -> dict:
    """The manifest at ``path``; an empty file is an empty manifest."""
    return yaml.safe_load(path.read_text(encoding="utf-8")) or {}


def names(manifests: list[dict]) -> dict[str, set]:
    """The metric, span and logger names every manifest declares, by section."""
    return {section: {name for manifest in manifests for name in manifest.get(section, {})}
            for section in SECTIONS}


def _merge_labels(first: dict, second: dict) -> dict:
    """The labels of one metric as two manifests declare them: every label, and a label's values are the union.

    A label with no ``values`` in either manifest is open (an id, a name), so the other manifest's values must not
    limit it.
    """
    merged = {label: spec or {} for label, spec in first.items()}
    for label, spec in second.items():
        spec = spec or {}
        known = merged.get(label)
        if known is None:
            merged[label] = spec
        elif "values" in known and "values" in spec:
            merged[label] = {**spec, **known, "values": list(dict.fromkeys([*known["values"], *spec["values"]]))}
        else:
            merged[label] = {key: value for key, value in {**spec, **known}.items() if key != "values"}
    return merged


def metrics(manifests: list[dict]) -> dict[str, dict]:
    """Each declared metric's entry by name, with ``.`` written as ``_`` as the metrics backend names it.

    A metric several manifests declare (every pod of a monorepo declares ``worker_healthy``) is one entry: the first
    manifest's keys, and the labels and label values of all of them.
    """
    found: dict[str, dict] = {}
    for manifest in manifests:
        for name, spec in (manifest.get("metrics") or {}).items():
            spec = spec if isinstance(spec, dict) else {}
            key = name.replace(".", "_")
            if key not in found:
                found[key] = spec
                continue
            labels = _merge_labels(found[key].get("labels") or {}, spec.get("labels") or {})
            found[key] = {**spec, **found[key], **({"labels": labels} if labels else {})}
    return found


def services(manifests: list[dict]) -> set:
    """The service names the manifests declare, whether as ``service:`` or as the keys of ``services:``."""
    found = set()
    for manifest in manifests:
        if isinstance(manifest.get("service"), str):
            found.add(manifest["service"])
        if isinstance(manifest.get("services"), dict):
            found |= set(manifest["services"])
    return found


def _kinds(spec: dict) -> set:
    declared = spec.get("kind", [])
    return {kind.lower() for kind in ([declared] if isinstance(declared, str) else declared)}


def serving_services(manifests: list[dict]) -> set:
    """The services with SERVER or CONSUMER spans: the ones whose error rate is worth an alert.

    A manifest with ``service:`` owns all its spans; one with a ``services:`` map owns the spans each service lists.
    """
    found = set()
    for manifest in manifests:
        spans = manifest.get("spans", {})
        owned = {}
        if isinstance(manifest.get("service"), str):
            owned[manifest["service"]] = list(spans)
        for name, spec in (manifest.get("services") or {}).items():
            owned[name] = list((spec or {}).get("spans", []))
        found |= {name for name, names in owned.items()
                  if any(_kinds(spans.get(span, {})) & {"server", "consumer"} for span in names)}
    return found
