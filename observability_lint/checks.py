"""The checks: what a query selects against what is declared.

Each takes a ``queries.Query`` and returns ``(errors, warnings)``. A query the check cannot judge (another query
language, an unknown datasource, a name built from a variable) returns nothing: unknown is not a failure.
"""
import re

from observability_lint import promql
from observability_lint.config import Config

SPAN_KINDS = {f"SPAN_KIND_{kind}" for kind in ("UNSPECIFIED", "INTERNAL", "SERVER", "CLIENT", "PRODUCER", "CONSUMER")}
STATUS_CODES = {f"STATUS_CODE_{code}" for code in ("UNSET", "OK", "ERROR")}
_VALUES = {"span_kind": SPAN_KINDS, "status_code": STATUS_CODES}
_WORDS = re.compile(r"\w+")
# Always there: the series name, and the histogram bucket bound that `by (le)` groups on.
_ALWAYS = {"__name__", "le"}


def _value_problems(label: str, op: str, value: str) -> list:
    """A span kind or status code that no series carries matches nothing, so the alert or panel is silent."""
    known = _VALUES.get(label)
    if known is None or promql.PLACEHOLDER in value:
        return []
    candidates = value.split("|") if op in {"=~", "!~"} else [value]
    if not all(_WORDS.fullmatch(candidate) for candidate in candidates):
        return []
    return [f"{label} {candidate!r} is not one of {', '.join(sorted(known))}" for candidate in candidates if candidate not in known]


def _undeclared_service(value: str, services: set, config: Config) -> bool:
    """A service no manifest declares and the repo does not say it reads (``external_spans``); not judged when
    no manifest declares one."""
    return bool(services) and promql.PLACEHOLDER not in value and value not in services and value not in config.external_spans


def _span_problems(selectors: list, config: Config, services: set, span_names: set) -> tuple[list, list]:
    errors, warnings = [], []
    spans = config.span_metrics
    for selector in selectors:
        if selector.name not in spans.metrics:
            errors.append(f"'{selector.name}' is not a span metric; the collector's are {', '.join(sorted(spans.metrics))}")
        # A service another repo owns, whose spans this one declares it reads (the ingress's, for an app's edge panels).
        external = next((config.external_spans[value] for label, op, value in selector.matchers
                         if label == "service_name" and op == "=" and value in config.external_spans), None)
        for label, op, value in selector.matchers:
            if label not in spans.labels | _ALWAYS:
                errors.append(f"'{selector.name}' has no label '{label}' (labels: {', '.join(sorted(spans.labels))})")
            errors += [f"'{selector.name}': {problem}" for problem in _value_problems(label, op, value)]
            if label == "service_name" and op == "=" and _undeclared_service(value, services, config):
                warnings.append(f"service_name '{value}' is not a service any manifest in this repo declares")
            declared = span_names if external is None else external
            if label == "span_name" and op == "=" and declared and promql.PLACEHOLDER not in value and value not in declared:
                where = "any manifest in this repo declares" if external is None else "external_spans declares for that service"
                errors.append(f"'{selector.name}': span_name '{value}' is not a span {where}")
    return errors, warnings


def _grouping_problems(parsed: promql.Parsed, config: Config) -> list:
    """Labels a ``by``/``on`` clause names, checked only when every series the query reads is a span metric."""
    if not parsed.selectors or any(selector.name is None or not selector.name.startswith(config.span_metrics.prefix)
                                   for selector in parsed.selectors):
        return []
    known = config.span_metrics.labels | _ALWAYS
    return [f"grouping by '{label}', which span metrics do not have" for label in parsed.grouping if label not in known]


def check_span_metrics(query, config: Config, services: set, span_names: frozenset = frozenset()) -> tuple[list, list]:
    """Check the span-metric series a PromQL query reads against the repo's declaration of them.

    ``span_names`` are the spans the manifests declare; an exact ``span_name`` outside them matches nothing. Regexes
    are not checked, and neither is anything when no manifest declares a span.
    """
    if config.datasources.get(query.datasource) != "promql":
        return [], []
    parsed = promql.parse(query.text)
    spans = [selector for selector in parsed.selectors
             if selector.name is not None and selector.name.startswith(config.span_metrics.prefix)]
    if not spans:
        return [], []
    if not config.span_metrics.enabled:
        return [f"{query.where}: reads span metrics, but observability/lint.yaml does not set span_metrics.enabled"], []
    errors, warnings = _span_problems(spans, config, services, span_names)
    errors += _grouping_problems(parsed, config)
    return [f"{query.where}: {error}" for error in errors], [f"{query.where}: {warning}" for warning in warnings]


# Series Prometheus makes itself, and the labels its scrape puts on every series.
_BUILT_IN_METRICS = {"up", "ALERTS", "ALERTS_FOR_STATE"}
_SCRAPE_LABELS = {"job", "instance"}
_HISTOGRAM_SUFFIXES = ("_bucket", "_count", "_sum")
_REWRITES = ("label_replace", "label_join")


def _declared_metric(name: str, declared: dict) -> dict | None:
    """The manifest entry of a series: its own name, or a histogram's name with the series suffix taken off."""
    if name in declared:
        return declared[name]
    for suffix in _HISTOGRAM_SUFFIXES:
        base = name.removesuffix(suffix)
        if base != name and declared.get(base, {}).get("type") == "histogram":
            return declared[base]
    return None


def _metric_label_problems(name: str, selector: promql.Selector, spec: dict) -> list:
    labels = spec.get("labels") or {}
    errors = []
    for label, op, value in selector.matchers:
        if label in labels:
            values = (labels[label] or {}).get("values")
            if values is not None:
                candidates = value.split("|") if op in {"=~", "!~"} else [value]
                if promql.PLACEHOLDER not in value and all(_WORDS.fullmatch(candidate) for candidate in candidates):
                    errors += [f"'{name}': {label} {candidate!r} is not one of {', '.join(map(str, values))}"
                               for candidate in candidates if candidate not in values]
        elif label not in _ALWAYS | _SCRAPE_LABELS:
            errors.append(f"'{name}' has no label '{label}' (labels: {', '.join(sorted(labels)) or 'none'})")
    return errors


def check_metrics(query, config: Config, declared: dict) -> tuple[list, list]:
    """Check the metrics a PromQL query reads against the ones the manifests declare.

    A metric must be declared, and so must the labels its matchers name (a declared enum also limits the values). The
    labels of a ``by``/``on`` clause must be on one of the metrics the query reads, unless it rewrites labels. Span
    metrics are the span check's, and nothing is judged when no manifest declares a metric.
    """
    if not declared or config.datasources.get(query.datasource) != "promql":
        return [], []
    parsed = promql.parse(query.text)
    errors, specs = [], []
    for selector in parsed.selectors:
        name = selector.name
        if name is None or name.startswith(config.span_metrics.prefix) or name in _BUILT_IN_METRICS or name.startswith("scrape_"):
            continue
        spec = _declared_metric(name, declared)
        if spec is None:
            errors.append(f"'{name}' is not a metric any manifest declares")
            continue
        specs.append(spec)
        errors += _metric_label_problems(name, selector, spec)
    if specs and len(specs) == len(parsed.selectors) and not any(word in query.text for word in _REWRITES):
        known = {label for spec in specs for label in spec.get("labels") or {}} | _ALWAYS | _SCRAPE_LABELS
        errors += [f"grouping by '{label}', which none of the metrics it reads has" for label in parsed.grouping if label not in known]
    return [f"{query.where}: {error}" for error in errors], []


# Datasources a dashboard can name without a uid.
_BUILT_IN = {"-- Mixed --", "-- Grafana --", "-- Dashboard --", "grafana"}


def check_datasource(query, config: Config) -> tuple[list, list]:
    """A query's datasource must be one the Grafana provides (its uid is in ``datasources``), a built-in or a variable."""
    uid = query.datasource
    if uid is None or "$" in uid or "[[" in uid or uid in _BUILT_IN or uid in config.datasources:
        return [], []
    return [f"{query.where}: datasource '{uid}' is not one of {', '.join(sorted(config.datasources))}; "
            "name it under `datasources:` in observability/lint.yaml if Grafana has it"], []


def check_error_rates(serving: set, found: list) -> tuple[list, list]:
    """A service with SERVER or CONSUMER spans should have an alert rule that names it (a warning, not a failure)."""
    alerts = [query.text for query in found if query.kind == "alert"]
    return [], [f"service '{service}' has SERVER or CONSUMER spans but no alert rule in observability/alerts/ names it"
                for service in sorted(serving) if not any(service in text for text in alerts)]
