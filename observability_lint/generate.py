"""Starting points for an app's alert rules and dashboard, so the same few definitions are not copied by hand.

Two things every app with spans needs, and that were copied between repos before this:

* two alert rules, written for ``alerts/<repo>.yaml``: **span success** (under 99% of the service's spans ended
  without error over a window) and **spans absent** (no span at all for longer than the service's cadence, which
  the span-success rule cannot see because span metrics expire 30 minutes after the last span and an empty result
  reads as healthy there), and on request a third, **latency** (the p95 duration over the window above a threshold);
* a dashboard for a service that runs on a schedule, with the same top row, an error-spans table and a logs panel.

Both are plain data builders. The output is meant to be committed and then edited like any other file; nothing is
regenerated over a hand edit.
"""
import yaml

from observability_lint.layout import GRID_WIDTH, UID_LIMIT

PROMETHEUS = {"type": "prometheus", "uid": "mimir"}
LOKI = {"type": "loki", "uid": "P8E80F9AEF21F6940"}
TEMPO = {"type": "tempo", "uid": "tempo"}
SUCCESS_THRESHOLD = 0.99
# The panel a rule links to (``__dashboardUid__`` / ``__panelId__``, which Grafana needs together), by the kind of dashboard
# ``web_dashboard`` or ``scheduled_dashboard`` builds. ``_dashboard`` numbers panels in order from 1, and the first panels of
# both are fixed, so the ids are too (a test checks each against the panel's title): the success rule opens the success-rate
# stat, the spans-absent rule the panel that shows the gap (requests by route, or the run duration), the latency rule the duration chart.
LINK_PANELS = {"web": {"success": 1, "absent": 5, "latency": 7}, "scheduled": {"success": 1, "absent": 2, "latency": 2}}
RATE_STEPS = [{"color": "red", "value": None}, {"color": "yellow", "value": 0.95}, {"color": "green", "value": SUCCESS_THRESHOLD}]


def _rule(uid: str, title: str, summary: str, description: str, expr: str, window_seconds: int, evaluator: dict,
          link: tuple[str, int] | None = None) -> dict:
    """One alert rule: a Mimir instant query and a threshold on it, notifying Discord, silent on no data.

    ``link`` is a ``(dashboard uid, panel id)``: the rule then opens that panel from Grafana's alert pages and the panel
    shows the rule's state changes.
    """
    if len(uid.encode("utf-8")) > UID_LIMIT:
        raise ValueError(f"rule uid '{uid}' is {len(uid.encode('utf-8'))} bytes; the limit is {UID_LIMIT}")
    return {
        "uid": uid, "title": title, "condition": "C", "for": "0s", "noDataState": "OK", "execErrState": "KeepLast",
        "notificationSettings": {"receiver": "Discord"},
        "annotations": {"summary": summary, "description": description,
                        **({"__dashboardUid__": link[0], "__panelId__": str(link[1])} if link else {})},
        "data": [
            {"refId": "A", "datasourceUid": PROMETHEUS["uid"], "relativeTimeRange": {"from": window_seconds, "to": 0},
             "model": {"refId": "A", "datasource": PROMETHEUS, "editorMode": "code", "instant": True, "range": False, "expr": expr}},
            {"refId": "C", "datasourceUid": "__expr__", "relativeTimeRange": {"from": 0, "to": 0},
             "model": {"refId": "C", "type": "threshold", "expression": "A", "datasource": {"type": "__expr__", "uid": "__expr__"},
                       "conditions": [{"evaluator": evaluator, "operator": {"type": "and"}, "query": {"params": ["C"]},
                                       "reducer": {"type": "last", "params": []}, "type": "query"}]}},
        ],
    }


LATENCY_QUANTILE = 0.95
LATENCY_MIN_CALLS = 10


def _latency_rule(prefix: str, name: str, service: str, title: str, window: str, threshold: str, span: str,
                  link: tuple[str, int] | None = None) -> dict:
    """The latency rule: the p95 duration over ``window`` is above ``threshold``, once the window holds enough calls.

    It measures ``span`` when one is named (a run, a poll cycle), else the service's SERVER spans, which are its
    requests. The collector's duration buckets are milliseconds and stop at 15 s, so a threshold over 15 s can never
    fire (the quantile saturates at the last bucket). Under ``LATENCY_MIN_CALLS`` calls in the window a single slow call
    would be the whole p95, so the rule stays quiet; a service that stopped is the spans-absent rule's job.
    """
    seconds = _seconds(threshold)
    if seconds > 15:
        raise ValueError(f"--latency-threshold {threshold} is over 15s, where the collector's duration buckets stop")
    selector = f'service_name="{service}", span_name="{span}"' if span else f'service_name="{service}", span_kind="SPAN_KIND_SERVER"'
    what = f"{span} spans" if span else "requests (SERVER spans)"
    expr = (f"histogram_quantile({LATENCY_QUANTILE}, sum by (le) (increase(traces_span_metrics_duration_bucket{{{selector}}}[{window}]))) "
            f"and (sum(increase(traces_span_metrics_duration_count{{{selector}}}[{window}])) >= {LATENCY_MIN_CALLS})")
    return _rule(f"{prefix}-{name}-span-latency", f"{title} Latency High", f"{title} is slow",
                 f"The p95 duration of {title}'s {what} was over {threshold} for the last {window} (the collector's duration "
                 f"buckets stop at 15s, so this is the slowest it can read). Check the duration panels on its dashboard, then "
                 f"slow spans in Tempo: {{resource.service.name=\"{service}\" && duration > {seconds}s}}. It stays quiet under "
                 f"{LATENCY_MIN_CALLS} calls in the window.",
                 expr, _seconds(window), {"type": "gt", "params": [seconds * 1000]}, link)


def span_rules(prefix: str, name: str, service: str, title: str, cadence: str, absent_window: str, success_window: str = "30m",
               latency_threshold: str = "", latency_span: str = "", dashboard_uid: str = "", dashboard_kind: str = "scheduled") -> list[dict]:
    """The span-success and spans-absent rules of ``service``, uids ``<prefix>-<name>-span-success`` and ``-spans-absent``.

    ``absent_window`` must be longer than the service's cadence (a Prometheus duration such as ``1h``); the rule fires
    when no span was seen in it. It works because Mimir keeps the history after a series expires, and an empty result
    is the healthy case, so the rule's ``noDataState`` is ``OK`` and its threshold ``> 0``.

    A ``latency_threshold`` (``1s``, ``10s``) adds a third rule, ``-span-latency``: the p95 duration over ``success_window``
    above it, of ``latency_span`` if given, else of the service's SERVER spans. See ``_latency_rule``.

    A ``dashboard_uid`` links each rule to a panel of that dashboard, which is of ``dashboard_kind`` (``web`` or
    ``scheduled``, as ``generate-dashboard --kind`` builds): see ``LINK_PANELS``.
    """
    if latency_span and not latency_threshold:
        raise ValueError("--latency-span needs --latency-threshold")
    if dashboard_kind not in LINK_PANELS:
        raise ValueError(f"--dashboard-kind '{dashboard_kind}' is not one of {', '.join(LINK_PANELS)}")
    if len(dashboard_uid.encode("utf-8")) > UID_LIMIT:
        raise ValueError(f"dashboard uid '{dashboard_uid}' is {len(dashboard_uid.encode('utf-8'))} bytes; the limit is {UID_LIMIT}")

    def link(rule: str):
        return (dashboard_uid, LINK_PANELS[dashboard_kind][rule]) if dashboard_uid else None

    selector = f'service_name="{service}"'
    seconds = _seconds(success_window)
    _seconds(absent_window)  # only to refuse one that is not a duration
    success = (f'sum(increase(traces_span_metrics_calls{{{selector}, status_code!="STATUS_CODE_ERROR"}}[{success_window}])) / '
               f'sum(increase(traces_span_metrics_calls{{{selector}}}[{success_window}]))')
    return [
        _rule(f"{prefix}-{name}-span-success", f"{title} Span Success Rate Low", f"{title} spans are failing",
              f"Fewer than {SUCCESS_THRESHOLD:.0%} of {title}'s spans ended without error over the last {success_window}. Check the Error Spans "
              f"and Warnings and errors panels on its dashboard, or in Tempo: {{resource.service.name=\"{service}\" && status=error}}. "
              f"A service that stopped running is its stale or spans-absent alert's job.",
              success, seconds, {"type": "lt", "params": [SUCCESS_THRESHOLD]}, link("success")),
        _rule(f"{prefix}-{name}-spans-absent", f"{title} Spans Missing", f"{title} has emitted no spans",
              f"No span from {service} reached the span metrics in the last {absent_window}; it runs {cadence}. Either it is not "
              f"running, or it runs and its telemetry is not arriving: check the pod's logs, the collector and its dashboard. The "
              f"span-success rule cannot see this, because span metrics expire 30 minutes after the last span and an empty result "
              f"reads as healthy there.",
              f"absent_over_time(traces_span_metrics_calls{{{selector}}}[{absent_window}])", 600, {"type": "gt", "params": [0]}, link("absent")),
    ] + ([_latency_rule(prefix, name, service, title, success_window, latency_threshold, latency_span, link("latency"))] if latency_threshold else [])


def _seconds(duration: str) -> int:
    """A Prometheus duration of one unit (``30m``, ``1h``, ``2d``) in seconds."""
    units = {"s": 1, "m": 60, "h": 3600, "d": 86400}
    if len(duration) < 2 or duration[-1] not in units or not duration[:-1].isdigit():
        raise ValueError(f"'{duration}' is not a duration such as 30m, 1h or 2d")
    return int(duration[:-1]) * units[duration[-1]]


def _stat(title: str, description: str, expr: str, gp: dict, unit: str = "percentunit", legend: str = "success rate") -> dict:
    """A stat panel. The default is a 0 to 1 share, red below 95% and green from 99%; any other unit is a plain number."""
    defaults = {"unit": unit, "color": {"mode": "thresholds"}}
    if unit == "percentunit":
        defaults.update({"min": 0, "max": 1, "decimals": 2, "thresholds": {"mode": "absolute", "steps": RATE_STEPS}})
    else:
        defaults.update({"decimals": 0, "thresholds": {"mode": "absolute", "steps": [{"color": "green", "value": None}]}})
    return {"type": "stat", "title": title, "description": description, "datasource": PROMETHEUS, "gridPos": gp,
            "fieldConfig": {"defaults": defaults, "overrides": []},
            "options": {"reduceOptions": {"calcs": ["lastNotNull"], "fields": "", "values": False}, "colorMode": "value",
                        "graphMode": "area", "textMode": "auto", "justifyMode": "auto"},
            "targets": [{"refId": "A", "datasource": PROMETHEUS, "editorMode": "code", "range": True, "expr": expr, "legendFormat": legend}]}


def _timeseries(title: str, description: str, targets: list[tuple[str, str]], gp: dict, unit: str = "ms") -> dict:
    return {"type": "timeseries", "title": title, "description": description, "datasource": PROMETHEUS, "gridPos": gp,
            "fieldConfig": {"defaults": {"unit": unit, "custom": {"drawStyle": "line", "lineWidth": 1, "fillOpacity": 10,
                                                                   "showPoints": "auto", "spanNulls": False}}, "overrides": []},
            "options": {"legend": {"displayMode": "list", "placement": "bottom"}, "tooltip": {"mode": "multi"}},
            "targets": [{"refId": chr(65 + number), "datasource": PROMETHEUS, "editorMode": "code", "range": True, "expr": expr,
                         "legendFormat": legend} for number, (legend, expr) in enumerate(targets)]}


def _position(x: int, y: int, w: int, h: int) -> dict:
    return {"x": x, "y": y, "w": w, "h": h}


def scheduled_dashboard(uid: str, title: str, service: str, run_span: str, cadence: str, description: str) -> dict:
    """A dashboard for a service that runs on a schedule, with no auto-refresh.

    Top row: span success rate over the selected range. Then the run's duration (p50 and p95) beside the p95 of every
    span by name, an Error Spans table (Tempo) beside the WARN and above log lines (Loki). Every row adds up to 24
    columns, which ``observability-lint check`` also requires. Add the app's own panels below.
    """
    if len(uid.encode("utf-8")) > UID_LIMIT:
        raise ValueError(f"dashboard uid '{uid}' is {len(uid.encode('utf-8'))} bytes; the limit is {UID_LIMIT}")
    selector = f'service_name="{service}"'
    buckets = f"traces_span_metrics_duration_bucket{{{selector}"
    panels = [
        _stat("Span success rate", f"Share of {title}'s spans that did not end in error over the selected range (span metrics). It runs "
              f"{cadence}, so this is a ratio of increases over the whole range, not a 5m rate.",
              f'sum(increase(traces_span_metrics_calls{{{selector}, status_code!="STATUS_CODE_ERROR"}}[$__range])) / '
              f'sum(increase(traces_span_metrics_calls{{{selector}}}[$__range]))', _position(0, 0, GRID_WIDTH, 6)),
        _timeseries("Run duration (p50 / p95)", f"Duration of {run_span} from span metrics (milliseconds), over 30 minute windows. The "
                    "duration buckets stop at 15 s, so a slower run reads as 15 s; use duration_sum / duration_count for long runs.",
                    [("p50", f'histogram_quantile(0.5, sum by (le) (increase({buckets}, span_name="{run_span}"}}[30m])))'),
                     ("p95", f'histogram_quantile(0.95, sum by (le) (increase({buckets}, span_name="{run_span}"}}[30m])))')],
                    _position(0, 6, 12, 8)),
        _timeseries("Span duration by step (p95)", "p95 of every span the service emits, by span name, over 30 minute windows "
                    "(milliseconds). A step that grows shows here before the run does.",
                    [("{{span_name}}", f"histogram_quantile(0.95, sum by (le, span_name) (increase({buckets}}}[30m])))")],
                    _position(12, 6, 12, 8)),
    ] + _error_spans_and_logs(title, service, 14)
    return _dashboard(uid, title, service, description, panels, "now-6h")


def _dashboard(uid: str, title: str, service: str, description: str, panels: list[dict], start: str) -> dict:
    """Number the panels and wrap them: no auto-refresh, the app's service name as the only tag."""
    for number, panel in enumerate(panels, 1):
        panel["id"] = number
    return {"uid": uid, "title": title, "description": description, "tags": [service], "editable": True, "graphTooltip": 0,
            "refresh": "", "schemaVersion": 42, "time": {"from": start, "to": "now"}, "timezone": "browser",
            "templating": {"list": []}, "links": [],
            "annotations": {"list": [{"builtIn": 1, "datasource": {"type": "grafana", "uid": "-- Grafana --"}, "enable": True, "hide": True,
                                      "iconColor": "rgba(0, 211, 255, 1)", "name": "Annotations & Alerts", "type": "dashboard"}]},
            "panels": panels}


def _error_spans_and_logs(title: str, service: str, y: int) -> list[dict]:
    """The Error Spans table (Tempo) beside the WARN and above log lines (Loki), 9 tall, at row ``y``."""
    return [
        {"type": "table", "title": "Error Spans", "description": f"Spans from {title} that ended in error (Tempo).", "datasource": TEMPO,
         "gridPos": _position(0, y, 12, 9), "fieldConfig": {"defaults": {}, "overrides": []}, "options": {},
         "targets": [{"refId": "A", "datasource": TEMPO, "queryType": "traceql", "limit": 20, "tableType": "traces",
                      "query": f'{{resource.service.name="{service}" && status=error}}'}]},
        {"type": "logs", "title": "Warnings and errors", "description": f"WARN and above from {title} (Loki).", "datasource": LOKI,
         "gridPos": _position(12, y, 12, 9), "options": {"showTime": True, "wrapLogMessage": True, "sortOrder": "Descending"},
         "targets": [{"refId": "A", "datasource": LOKI, "queryType": "range",
                      "expr": f'{{service_name="{service}"}} | severity_text=~"WARN|ERROR|FATAL"'}]},
    ]


def _edge_panels(title: str, edge_service: str, edge_span: str, y: int) -> list[dict]:
    """A row of what the ingress saw for the app: four stats at ``y + 1`` (6 tall) and two charts below them (8 tall).

    Reads the ingress's span metrics under ``edge_span`` (the collector names each ingress server span after the app it
    routes to). They count what never reaches a pod as well, a 502 or 503 while a deployment rolls.
    """
    selector = f'service_name="{edge_service}", span_name="{edge_span}"'
    calls = f"traces_span_metrics_calls{{{selector}}}"
    buckets = f"traces_span_metrics_duration_bucket{{{selector}}}"
    return [
        {"type": "row", "title": f"Edge ({edge_service})", "collapsed": False, "gridPos": _position(0, y, 24, 1), "panels": []},
        _stat("Edge success rate", f"Share of requests {edge_service} served for {title} that did not end in a 5xx over the selected range. "
              "Unlike the request panels above, this includes requests that failed before reaching a pod (a 502 or 503 while the "
              "deployment rolls), which the app never sees. Public traffic only: in-cluster probes bypass the ingress.",
              f'sum(increase(traces_span_metrics_calls{{{selector}, http_status_code!~"5.."}}[$__range])) / sum(increase({calls}[$__range]))',
              _position(0, y + 1, 6, 6), legend="success rate"),
        _stat("Edge requests", f"Requests {edge_service} routed to {title} over the selected range (span name `{edge_span}`, set by the "
              "collector from the request's host).", f"sum(increase({calls}[$__range]))", _position(6, y + 1, 6, 6), unit="short", legend="requests"),
        _stat("Edge 5xx", f"Requests {edge_service} answered with a 5xx for {title} over the selected range: the app failing, or no "
              "healthy pod behind the Service.",
              f'sum(increase(traces_span_metrics_calls{{{selector}, http_status_code=~"5.."}}[$__range])) or vector(0)',
              _position(12, y + 1, 6, 6), unit="short", legend="5xx"),
        _stat("Edge duration p95", f"p95 of the request duration as {edge_service} saw it, in milliseconds: the app's time plus the proxy "
              "hop. The duration buckets stop at 15 s.", f"histogram_quantile(0.95, sum by (le) (increase({buckets}[$__range])))",
              _position(18, y + 1, 6, 6), unit="ms", legend="p95"),
        _timeseries("Edge requests by status", f"Requests per hour by HTTP status code at {edge_service}, for {title}.",
                    [("{{http_status_code}}", f"sum by (http_status_code) (increase({calls}[1h]))")], _position(0, y + 7, 12, 8), unit="short"),
        _timeseries("Edge duration (p50 / p95)", f"From span metrics, in milliseconds, over 1 hour windows, as {edge_service} saw it.",
                    [("p50", f"histogram_quantile(0.5, sum by (le) (increase({buckets}[1h])))"),
                     ("p95", f"histogram_quantile(0.95, sum by (le) (increase({buckets}[1h])))")], _position(12, y + 7, 12, 8)),
    ]


def web_dashboard(uid: str, title: str, service: str, description: str, client_spans: tuple[str, ...] = (),
                  edge_span: str = "", edge_service: str = "ingress-nginx") -> dict:
    """A dashboard for a web service, with no auto-refresh and a week of history.

    Top row, over the selected range: the share of requests that did not fail with a 5xx, the request count, the spans
    that ended in error and the p95 request duration. Then requests by route beside the status-code mix, request
    duration by route, one row per ``client_spans`` name (calls, errors and duration of an outgoing call such as an SMTP
    send), an Edge row when ``edge_span`` is given (what ``edge_service`` saw for the app: see ``_edge_panels``), and the
    Error Spans table beside the logs.

    A request is a SERVER span and a success is a status code under 500 (a 404 is the visitor's, not the site's).
    The collector sets that status code on the span, so a service on either HTTP semantic convention reports it. Smoke
    probes are requests too and are counted: on a quiet site they are most of the traffic.
    """
    if len(uid.encode("utf-8")) > UID_LIMIT:
        raise ValueError(f"dashboard uid '{uid}' is {len(uid.encode('utf-8'))} bytes; the limit is {UID_LIMIT}")
    server = f'service_name="{service}", span_kind="SPAN_KIND_SERVER"'
    buckets = f"traces_span_metrics_duration_bucket{{{server}}}"
    calls = f"traces_span_metrics_calls{{{server}}}"
    panels = [
        _stat("Request success rate", f"Share of {title}'s requests that did not end in a 5xx over the selected range (SERVER spans). "
              "4xx counts as a success: a visitor's wrong URL is not the site failing.",
              f'sum(increase(traces_span_metrics_calls{{{server}, http_status_code!~"5.."}}[$__range])) / sum(increase({calls}[$__range]))',
              _position(0, 0, 6, 6), legend="success rate"),
        _stat("Requests", "Requests served over the selected range, smoke probes included.", f"sum(increase({calls}[$__range]))",
              _position(6, 0, 6, 6), unit="short", legend="requests"),
        _stat("Spans in error", f"Spans of any kind from {title} that ended in error over the selected range.",
              f'sum(increase(traces_span_metrics_calls{{service_name="{service}", status_code="STATUS_CODE_ERROR"}}[$__range])) or vector(0)',
              _position(12, 0, 6, 6), unit="short", legend="errors"),
        _stat("Request duration p95", "p95 of the request duration over the selected range, in milliseconds. The duration buckets stop at 15 s.",
              f"histogram_quantile(0.95, sum by (le) (increase({buckets}[$__range])))", _position(18, 0, 6, 6), unit="ms", legend="p95"),
        _timeseries("Requests by route", "Requests per hour by span name, which is the route template (never the raw path).",
                    [("{{span_name}}", f"sum by (span_name) (increase({calls}[1h]))")], _position(0, 6, 12, 8), unit="short"),
        _timeseries("Status codes", "Requests per hour by HTTP status code.",
                    [("{{http_status_code}}", f"sum by (http_status_code) (increase({calls}[1h]))")], _position(12, 6, 12, 8), unit="short"),
        _timeseries("Request duration (p50 / p95)", "From span metrics, in milliseconds, over 1 hour windows.",
                    [("p50", f"histogram_quantile(0.5, sum by (le) (increase({buckets}[1h])))"),
                     ("p95", f"histogram_quantile(0.95, sum by (le) (increase({buckets}[1h])))")], _position(0, 14, 12, 8)),
        _timeseries("Request duration by route (p95)", "p95 per route, over 1 hour windows, in milliseconds.",
                    [("{{span_name}}", f"histogram_quantile(0.95, sum by (le, span_name) (increase({buckets}[1h])))")], _position(12, 14, 12, 8)),
    ]
    y = 22
    for name in client_spans:
        selector = f'service_name="{service}", span_name="{name}"'
        panels.append(_timeseries(f"{name}: calls and errors", f"Calls of {name} per hour, and the ones that ended in error.",
                                  [("calls", f"sum(increase(traces_span_metrics_calls{{{selector}}}[1h]))"),
                                   ("errors", f'sum(increase(traces_span_metrics_calls{{{selector}, status_code="STATUS_CODE_ERROR"}}[1h])) or vector(0)')],
                                  _position(0, y, 12, 8), unit="short"))
        panels.append(_timeseries(f"{name}: duration (p50 / p95)", f"Duration of {name}, in milliseconds, over 1 hour windows.",
                                  [("p50", f"histogram_quantile(0.5, sum by (le) (increase(traces_span_metrics_duration_bucket{{{selector}}}[1h])))"),
                                   ("p95", f"histogram_quantile(0.95, sum by (le) (increase(traces_span_metrics_duration_bucket{{{selector}}}[1h])))")],
                                  _position(12, y, 12, 8)))
        y += 8
    if edge_span:
        panels += _edge_panels(title, edge_service, edge_span, y)
        y += 15
    panels += _error_spans_and_logs(title, service, y)
    return _dashboard(uid, title, service, description, panels, "now-7d")


class _PlainDumper(yaml.SafeDumper):
    """A YAML dumper that repeats a shared dict instead of writing ``&id001`` anchors, which a rule file should not have."""

    def ignore_aliases(self, data):
        return True


def rules_yaml(rules: list[dict]) -> str:
    """The rules as the YAML list that goes under ``spec.rules`` of a ``GrafanaAlertRuleGroup``."""
    return yaml.dump(rules, Dumper=_PlainDumper, sort_keys=False, width=140)
