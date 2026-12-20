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


def services(manifests: list[dict]) -> set:
    """The service names the manifests declare, whether as ``service:`` or as the keys of ``services:``."""
    found = set()
    for manifest in manifests:
        if isinstance(manifest.get("service"), str):
            found.add(manifest["service"])
        if isinstance(manifest.get("services"), dict):
            found |= set(manifest["services"])
    return found
