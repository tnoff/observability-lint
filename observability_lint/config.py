"""The repo's lint settings: ``observability/lint.yaml``, every key optional.

```yaml
span_metrics:
  enabled: true                 # the collector turns spans into metrics; without this, a query on them is an error
  prefix: traces_span_metrics   # default
  metrics: [calls, duration_bucket, duration_count, duration_sum]   # default; the suffixes after the prefix
  labels: [service_name, span_name, span_kind, status_code, job, collector_instance_id]   # default
  extra_labels: [http_status_code]   # added to labels: the collector's `dimensions:`
external_spans:                 # spans another service emits that this repo's queries read: service -> span names
  ingress-nginx: ["ingress eastbay"]
datasources:                    # datasource uid -> promql | logql | traceql; added to the defaults
  mimir: promql
```

The defaults are the names the OpenTelemetry collector's ``spanmetrics`` connector gives its series and the labels
that connector and this fleet's scrape put on them. What the collector is really configured to emit is not read
from anywhere: the repo says so here, and a live check against the metrics backend is what catches a repo that
says it wrongly.
"""
from pathlib import Path
from typing import NamedTuple

import yaml

FOLDER = Path("observability")
CONFIG = FOLDER / "lint.yaml"
_PREFIX = "traces_span_metrics"
_METRICS = ("calls", "duration_bucket", "duration_count", "duration_sum")
_LABELS = ("service_name", "span_name", "span_kind", "status_code", "job", "collector_instance_id")
# `loki` is Loki's uid in docker-apps; the uid Grafana generated for it first stays accepted until every repo has moved.
_DATASOURCES = {"mimir": "promql", "tempo": "traceql", "loki": "logql", "P8E80F9AEF21F6940": "logql"}
_LANGUAGES = {"promql", "logql", "traceql"}


class SpanMetrics(NamedTuple):
    """The series the collector derives from spans, as the repo declares them."""
    enabled: bool
    prefix: str
    metrics: frozenset
    labels: frozenset


class Config(NamedTuple):
    """The settings: the span-metrics declaration, which datasource uid speaks which query language, and the spans
    of other services (``external_spans``: service name -> the span names this repo may read from it)."""
    span_metrics: SpanMetrics
    datasources: dict
    external_spans: dict


def _strings(section: dict, key: str, default: tuple) -> list:
    value = section.get(key, list(default))
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        raise ValueError(f"{CONFIG}: span_metrics.{key} must be a list of strings")
    return value


def _span_metrics(section) -> SpanMetrics:
    if not isinstance(section, dict):
        raise ValueError(f"{CONFIG}: span_metrics must be a mapping")
    prefix = section.get("prefix", _PREFIX)
    if not isinstance(prefix, str) or not prefix or not isinstance(section.get("enabled", False), bool):
        raise ValueError(f"{CONFIG}: span_metrics needs a boolean enabled and a non-empty string prefix")
    metrics = frozenset(f"{prefix}_{suffix}" for suffix in _strings(section, "metrics", _METRICS))
    labels = frozenset(_strings(section, "labels", _LABELS) + _strings(section, "extra_labels", ()))
    return SpanMetrics(section.get("enabled", False), prefix, metrics, labels)


def _datasources(section) -> dict:
    if not isinstance(section, dict) or not set(section.values()) <= _LANGUAGES:
        raise ValueError(f"{CONFIG}: datasources must map a uid to one of {', '.join(sorted(_LANGUAGES))}")
    return {**_DATASOURCES, **section}


def _external_spans(section) -> dict:
    if not isinstance(section, dict) or not all(
            isinstance(service, str) and isinstance(names, list) and names and all(isinstance(name, str) for name in names)
            for service, names in section.items()):
        raise ValueError(f"{CONFIG}: external_spans must map a service name to a non-empty list of span names")
    return {service: frozenset(names) for service, names in section.items()}


def load(root: Path, folder: Path = FOLDER) -> Config:
    """The settings under ``root``/``folder``; the defaults when it has no ``lint.yaml``."""
    path = root / folder / "lint.yaml"
    raw = (yaml.safe_load(path.read_text(encoding="utf-8")) if path.exists() else None) or {}
    if not isinstance(raw, dict):
        raise ValueError(f"{CONFIG} must be a mapping")
    return Config(_span_metrics(raw.get("span_metrics", {})), _datasources(raw.get("datasources", {})),
                  _external_spans(raw.get("external_spans", {})))
