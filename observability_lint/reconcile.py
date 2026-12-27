"""Compare a manifest with what the metrics and trace backends hold for its service.

``check`` reads files; this reads the live backends, so a manifest that says one thing while the service does another
shows up: a metric, label, span or attribute the service emits that no manifest declares, and one a manifest declares
that the service does not emit. Nothing here writes anywhere.

Every function takes ``get``, a callable that fetches a URL and returns the decoded JSON, so a test needs no network.
Mimir is read through its Prometheus API (``/prometheus/api/v1``) and Tempo through ``/api/v2/search``.

What counts as emitted: for metrics, a series present in an instant query (so a metric the service stopped emitting at
the last deploy is a note, not drift); for spans, anything Tempo holds for the service in the window.
"""
import json
import re
import time
import urllib.parse
import urllib.request
from typing import Callable, NamedTuple

# Names and labels the scrape or the OpenTelemetry-to-Prometheus conversion adds, which no manifest declares.
_BACKEND_METRICS = re.compile(r"(traces_span_metrics_.*|target_info|up|scrape_.*)")
_BACKEND_LABELS = {"__name__", "job", "instance", "le", "quantile", "service_name", "service_instance_id", "service_namespace"}
# The metrics an instrumentation library emits, named after the OpenTelemetry semantic conventions.
_INSTRUMENTATION = re.compile(r"(db_client|http_client|http_server|rpc_client|rpc_server|messaging|process|runtime|system)_.*")
_INSTRUMENTATION_SCOPE = "opentelemetry.instrumentation."
_FAMILY = re.compile(r"_(bucket|count|sum|total)$")
_UNIT_SUFFIX = {"s": "_seconds", "By": "_bytes"}
_ATTRIBUTES_ALWAYS_IGNORED = ("code.",)
_UNITS = {"s": 1, "m": 60, "h": 3600, "d": 86400}
_TIMEOUT = 60


class Report(NamedTuple):
    """What the comparison found: ``errors`` fail the run, ``warnings`` and ``notes`` do not."""
    errors: list
    warnings: list
    notes: list


def seconds(text: str) -> int:
    """``90s``, ``10m``, ``24h`` or ``7d`` as seconds."""
    match = re.fullmatch(r"(\d+)([smhd])", text)
    if not match:
        raise ValueError(f"'{text}' is not a duration like 10m, 24h or 7d")
    return int(match[1]) * _UNITS[match[2]]


def http_get(url: str) -> dict:
    """Fetch a URL and decode its JSON; a failure is a ``RuntimeError`` naming the URL."""
    if urllib.parse.urlparse(url).scheme not in {"http", "https"}:
        raise RuntimeError(f"{url}: not an http(s) URL")
    try:
        # The scheme is checked above, so this cannot open a file or a custom scheme.
        with urllib.request.urlopen(url, timeout=_TIMEOUT) as response:  # nosec B310
            return json.load(response)
    except (OSError, ValueError) as error:
        raise RuntimeError(f"{url}: {error}") from error


def _url(base: str, path: str, **params) -> str:
    return f"{base.rstrip('/')}{path}?{urllib.parse.urlencode(params)}"


def _prefix(name: str, prefixes: list) -> bool:
    return any(name.startswith(prefix) for prefix in prefixes)


def variants(name: str, spec: dict) -> set:
    """The series names a declared metric becomes in Mimir: a unit suffix, ``_total`` for a counter, the three series of a histogram."""
    base = name.replace(".", "_")
    names = {base}
    suffix = _UNIT_SUFFIX.get(str(spec.get("unit", "")), "")
    if suffix and not base.endswith(suffix):
        names.add(base + suffix)
    if spec.get("type") == "counter":
        names |= {item + "_total" for item in names}
    if spec.get("type") == "histogram":
        names |= {item + tail for item in names for tail in ("_bucket", "_count", "_sum")}
    return names


def family(name: str) -> str:
    """A series name without its histogram or counter suffix."""
    return _FAMILY.sub("", name)


def _scope_prefixes(manifest: dict) -> list:
    return [str(scope) for scope in (manifest.get("ignore") or {}).get("scopes") or []]


def _selector(service: str, extra: str = "") -> str:
    return '{job="%s"%s}' % (service, extra)


def _names(get: Callable, base: str, selector: str, start: int, end: int) -> set:
    found = get(_url(base, "/prometheus/api/v1/label/__name__/values", **{"match[]": selector, "start": start, "end": end}))
    return {name for name in found.get("data", []) if not _BACKEND_METRICS.fullmatch(name)}


def _live(get: Callable, base: str, service: str, now: int) -> set:
    found = get(_url(base, "/prometheus/api/v1/query", query=f"count by (__name__) ({_selector(service)})", time=now))
    return {row["metric"]["__name__"] for row in found.get("data", {}).get("result", [])
            if not _BACKEND_METRICS.fullmatch(row["metric"]["__name__"])}


def _undeclared(live_names: set, known: set, manifest: dict) -> tuple[list, list]:
    """The live series no manifest metric explains, one entry per metric family."""
    errors, warnings = [], []
    ignores_instrumentation = any(scope.startswith(_INSTRUMENTATION_SCOPE) for scope in _scope_prefixes(manifest))
    for name in sorted({family(name) for name in live_names - known}):
        if ignores_instrumentation and _INSTRUMENTATION.fullmatch(name):
            warnings.append(f"metric '{name}' is emitted but not declared; it looks like an instrumentation library's, which "
                            f"this manifest ignores (ignore.scopes {_INSTRUMENTATION_SCOPE}), so declare it if it should be checked")
        else:
            errors.append(f"metric '{name}' is emitted but no manifest declares it")
    return errors, warnings


def _value_problems(get: Callable, base: str, args: dict, name: str, label: str, entry: dict) -> list:
    """One declared label's values in the backend against its ``values`` list and ``max_values`` bound."""
    found = get(_url(base, f"/prometheus/api/v1/label/{label}/values", **args)).get("data", [])
    outside = sorted(value for value in found if "values" in entry and value not in {str(item) for item in entry["values"]})
    problems = []
    if outside:
        problems.append(f"metric '{name}' label '{label}' has values the manifest does not list: {', '.join(outside[:5])}"
                        f"{' ...' if len(outside) > 5 else ''}")
    if "max_values" in entry and len(found) > entry["max_values"]:
        problems.append(f"metric '{name}' label '{label}' has {len(found)} values, over its max_values {entry['max_values']}")
    return problems


def _label_problems(get: Callable, base: str, service: str, name: str, spec: dict, window: tuple) -> list:
    """The labels and values of one declared metric against what the backend holds, over the window."""
    selector = _selector(service, f',__name__=~"{"|".join(sorted(variants(name, spec)))}"')
    args = {"match[]": selector, "start": window[0], "end": window[1]}
    seen = set(get(_url(base, "/prometheus/api/v1/labels", **args)).get("data", []))
    declared = {label.replace(".", "_"): entry or {} for label, entry in (spec.get("labels") or {}).items()}
    problems = [f"metric '{name}' has the label '{label}' in the backend that its manifest does not declare"
                for label in sorted(seen - set(declared) - _BACKEND_LABELS)]
    for label, entry in sorted(declared.items()):
        if label in seen and ("values" in entry or "max_values" in entry):
            problems += _value_problems(get, base, args, name, label, entry)
    return problems


def _declared_status(get: Callable, base: str, service: str, declared: dict, state: tuple, window: tuple) -> tuple[list, list]:
    """Each declared metric: its labels when it is emitted now, a warning when it is not."""
    live, in_window = state
    errors, warnings = [], []
    for name, spec in sorted(declared.items()):
        series = variants(name, spec)
        if series & live:
            errors += _label_problems(get, base, service, name, spec, window)
        elif series & in_window:
            warnings.append(f"metric '{name}' is declared and was emitted in the window, but is not present now")
        else:
            warnings.append(f"metric '{name}' is declared but was not emitted in the window")
    return errors, warnings


def metrics(get: Callable, base: str, manifest: dict, service: str, window: int, now: int) -> Report:
    """Compare the manifest's metrics with the series Mimir holds for ``job="<service>"``."""
    declared = {name: spec or {} for name, spec in (manifest.get("metrics") or {}).items()}
    known = {series: name for name, spec in declared.items() for series in variants(name, spec)}
    in_window = _names(get, base, _selector(service), now - window, now)
    live = _live(get, base, service, now)
    errors, warnings = _undeclared(live, set(known), manifest)
    notes = [f"metric '{name}' was emitted in the window but is gone now" for name in sorted({family(n) for n in in_window - live - set(known)})]
    more_errors, more_warnings = _declared_status(get, base, service, declared, (live, in_window), (now - window, now))
    return Report(errors + more_errors, warnings + more_warnings, notes)


def _declared_spans(manifest: dict, service: str) -> dict:
    declared = manifest.get("spans") or {}
    owned = ((manifest.get("services") or {}).get(service) or {}).get("spans")
    return {name: declared.get(name) or {} for name in owned} if owned is not None else {name: spec or {} for name, spec in declared.items()}


def _trace_query(service: str, manifest: dict, condition: str = "") -> str:
    """The TraceQL filter for the service, leaving out the scopes the manifest ignores. A TraceQL string takes no
    backslash escapes, so a scope's dots stay as they are and match any character. ``condition`` is one more test on
    the span, such as the attribute it must carry."""
    scopes = _scope_prefixes(manifest)
    exclude = f' && instrumentation:name !~ "{"|".join(scope + ".*" for scope in scopes)}"' if scopes else ""
    return '{resource.service.name="%s"%s%s}' % (service, f" && {condition}" if condition else "", exclude)


def _attribute(key: str) -> str:
    """A span attribute as TraceQL writes it: bare when it is a plain dotted name, quoted when it is not."""
    return f"span.{key}" if re.fullmatch(r"[A-Za-z_][\w.]*", key) else 'span."%s"' % key.replace("\\", "\\\\").replace('"', '\\"')


def _kept(get: Callable, base: str, args: dict, service: str, manifest: dict, key: str) -> bool:
    """Whether a span outside the ignored scopes carries the attribute. Tempo's tag list is the service's tags whichever
    scope sets them and takes no account of the filter, so each tag is looked for in the spans that are kept."""
    query = _trace_query(service, manifest, f"{_attribute(key)} != nil")
    return bool(get(_url(base, "/api/search", q=query, limit=1, start=args["start"], end=args["end"])).get("traces"))


def _attribute_errors(get: Callable, base: str, args: dict, declared: dict, manifest: dict, service: str) -> list:
    keys = {key for scope in get(_url(base, "/api/v2/search/tags", scope="span", **args)).get("scopes", []) for key in scope.get("tags", [])}
    known = {key for spec in declared.values() for key in spec.get("attributes") or {}}
    skipped = [*_ATTRIBUTES_ALWAYS_IGNORED, *((manifest.get("ignore") or {}).get("attributes") or [])]
    found = [key for key in sorted(keys - known) if not _prefix(key, skipped)]
    if _scope_prefixes(manifest):
        found = [key for key in found if _kept(get, base, args, service, manifest, key)]
    return [f"span attribute '{key}' is emitted but no span in the manifest declares it" for key in found]


def spans(get: Callable, base: str, manifest: dict, service: str, window: int, now: int) -> Report:
    """Compare the manifest's spans and attributes with what Tempo holds for the service, leaving out ignored scopes."""
    declared = _declared_spans(manifest, service)
    ignore = manifest.get("ignore") or {}
    args = {"q": _trace_query(service, manifest), "start": now - window, "end": now}
    seen = {item["value"] for item in get(_url(base, "/api/v2/search/tag/span:name/values", **args)).get("tagValues", [])
            if item.get("value")}
    errors = [f"span '{name}' is emitted but no manifest declares it" for name in sorted(seen - set(declared))
              if not _prefix(name, ignore.get("spans") or [])]
    warnings = [f"span '{name}' is declared but was not emitted in the window" for name in sorted(set(declared) - seen)]
    return Report(errors + _attribute_errors(get, base, args, declared, manifest, service), warnings, [])


def run(get: Callable, manifest: dict, service: str, urls: dict, window: int, now: int | None = None) -> Report:
    """Metrics (when ``urls`` has ``mimir``) and spans (``tempo``), joined into one report."""
    stamp = int(time.time()) if now is None else now
    parts = []
    if urls.get("mimir"):
        parts.append(metrics(get, urls["mimir"], manifest, service, window, stamp))
    if urls.get("tempo"):
        parts.append(spans(get, urls["tempo"], manifest, service, window, stamp))
    return Report(*(sum((list(getattr(part, field)) for part in parts), []) for field in Report._fields))
