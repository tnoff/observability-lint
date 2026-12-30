# observability-lint

Lints a repo's `observability/` folder (Grafana dashboards and alert rules) against the `telemetry.yaml`
manifests the repo ships, so a renamed span, metric or label cannot leave a panel blank or an alert silent.
It is part of the plan in [tnoff/docker-apps#2341](https://github.com/tnoff/docker-apps/issues/2341).

**Status: early.** `check` reads the queries in `observability/` and checks the span metrics they use (below). More
checks arrive in following changes:

- every span, logger and label named in a LogQL or TraceQL selector exists in a manifest;
- a label used in `by()` or as a dashboard variable is bounded;
- a service with SERVER or CONSUMER spans has an error-rate rule (a warning);
- the datasource uids are ones docker-apps provides.

## Metrics

When a manifest declares any metric, every metric a PromQL query reads must be declared too, and so must the labels
its matchers name. A histogram is declared once under its base name (`type: histogram`) and its `_bucket`, `_count`
and `_sum` series resolve to it. A label with `values:` also limits what a matcher may say (`condition="Ready"`), and a
`by` or `on` label must be on one of the metrics the query reads (not checked when the query rewrites labels with
`label_replace` or `label_join`). `job` and `instance` (the scrape's) and `le` are always allowed; `up`, `ALERTS`,
`scrape_*` and the span metrics are not judged here. A `.` in a declared name is read as `_`, as the backend names it.
A repo whose manifests declare no metric is not judged at all.

A manifest can be written by hand for series the repo does not emit itself (`source: manual`), which is how a platform
repo says what it reads from kube-state-metrics or the metrics of a backend: name the metric as the backend exposes
it, and list the labels the queries use.

`--folder` points `check` at another folder than `observability/`, for a repo that keeps several (`check . --folder
observability/platform`): its `dashboards/`, `alerts/` and `lint.yaml` are read from there, and so are the manifests,
instead of every manifest in the repo.

`--no-manifests` is for a folder that has none because it only reads other components' telemetry, such as a system
dashboard with a tile for each of a system's parts (`check . --folder observability/systems/hathor --no-manifests`). It
still checks the layout, uids, panel links and datasources, but not the queries against a manifest: the metrics and spans
they read are declared in the repos of the components that emit them.

`library-panels/*.json` are the models of Grafana library panels, a panel a library repo owns and system dashboards embed
by uid and name. The Operator's `GrafanaLibraryPanel` takes the file as the panel itself, so it is a bare panel: its
queries are checked like a dashboard panel's, and a file with no `name` (Grafana names the library panel from it, not from
`title`) or no `type` fails. A dashboard panel with a `libraryPanel` reference needs both its `uid` and its `name`.
Library panels read a variable the embedding dashboard defines, so the check cannot see it; run their queries once by hand.

## Span metrics

The collector turns spans into metrics (`traces_span_metrics_*`), so no manifest declares them. A repo says whether
they are on, and may override what they are called, in `observability/lint.yaml`:

```yaml
span_metrics:
  enabled: true                 # without this, a query on span metrics is an error
  prefix: traces_span_metrics   # default
  metrics: [calls, duration_bucket, duration_count, duration_sum]   # default
  labels: [service_name, span_name, span_kind, status_code, job, collector_instance_id]   # default
  extra_labels: [http_status_code]   # the collector's configured dimensions, added to labels
```

A query fails when it reads a metric or label that is not declared, uses a `span_kind` or `status_code` value no
series carries (`SERVER` instead of `SPAN_KIND_SERVER`), reads an exact `span_name` that no manifest declares, or
groups by a label span metrics lack. A `service_name` that no manifest declares is a warning. The file is the
only source: nothing is read from the collector's own config, so the live reconcile against the metrics
backend is what catches a repo that declares it wrongly.

A repo's panels may read spans another service emits (an app's edge panels read the ingress's, which a platform
config names after the app). Declare them in `lint.yaml`, so they are checked rather than skipped:

```yaml
external_spans:
  ingress-nginx: ["ingress shop"]   # service name -> the span names this repo may read from it
```

A query on that `service_name` is not warned about, and its exact `span_name` must be one of the names listed.

## Catalog

A repo that keeps its own `catalog-info.yaml` can have its alert rules and manifests checked against it. It is off until
the repo opts in, in `observability/lint.yaml`:

```yaml
catalog:
  enabled: true
  file: catalog-info.yaml   # default, relative to the repo root
  level: warn               # default: findings are warnings; `error` makes them failures
```

It reads only what the repo can prove: its own file, never the Backstage API. A rule or manifest that names a Component the
file does not define is not judged (the cluster-wide check reads the whole catalog), and a label that is a template
(`{{ ... }}`) is not either. Findings:

- a Component of the file has no `type`, `system`, `owner` or `lifecycle`;
- a rule has no `system` or no `component` label;
- a rule's `component` is a library: it has no workload to alert on, so the message names the Component that depends on it;
- a rule's `component` is in the file and belongs to another system than the rule's `system` label;
- a rule's `folderRef` is not `system-<system label>`, the Grafana folder of that system;
- a manifest's `component` is not a Component of the file.

Adopt it at the default level first: the findings print as warnings and nothing fails, so a repo sees what it has before
it decides to make them errors.

## Reconciling with the backends

`check` reads files. `reconcile` reads the running system, so a manifest that says one thing while the service does
another shows up. It only reads, and it needs the backends' URLs (a `kubectl port-forward` to Mimir and Tempo does):

```bash
observability-lint reconcile --manifest discord_db/telemetry.yaml --service discord-db \
    --mimir http://localhost:9009 --tempo http://localhost:3200 --window 24h
```

`--service` is the metrics' `job` and the spans' `service.name` (default: the manifest's `service:`).

- **Metrics** (Mimir). A series present now that no manifest metric explains is an error, once per metric family. A
  metric the service stopped emitting in the window (a rename at the last deploy) is a note, not drift. For a declared
  metric that is present, a label the backend has and the manifest lacks is an error, and so are label values outside a
  `values` list and more values than `max_values`. A declared metric that was not emitted is a warning: a counter that
  only exists after its first event is normal. A metric that looks like an instrumentation library's (`db_client_*`,
  `http_client_*`, ...) is only a warning when the manifest ignores `opentelemetry.instrumentation.` scopes, which
  Mimir cannot tell apart from the service's own.
- **Spans** (Tempo). A span name or attribute key emitted and not declared is an error and a declared span that was not
  emitted is a warning. Spans from the scopes in `ignore.scopes` are left out by the query itself, and `ignore.spans` and
  `ignore.attributes` prefixes (and `code.`) are skipped. Attribute values are not compared yet.
- Logs are not compared.

It exits 1 when it finds an error, and 2 when it cannot run. The window is how far back counts as emitted: a span
that only a weekly job emits needs `--window 7d`, and the retention of the backend caps it. A manifest older than the
deployed image reports drift that is only lag, so run it against the manifest of the deployed version.

## Uids and the dashboard grid

`check` also reads the files themselves. A rule `uid` in `alerts/*.yaml` or a dashboard `uid` longer than 40 bytes is an
error, because the Grafana Operator rejects the whole rule group. Panels are grouped by `gridPos.y`, per dashboard and
inside each collapsed row: panels that overlap or leave a gap are an error, and a row that does not add up to 24 columns
is a warning (two panels are 12 wide each, three are 8, four are 6). A tall panel counts towards the rows it spans.

## Generating rules and a dashboard

Every app with spans wants the same two alert rules and, if it runs on a schedule, the same dashboard, so two commands
print them instead of being copied between repos by hand. The output is meant to be committed and edited like any other
file; nothing is regenerated over a hand edit.

```bash
# the span-success and spans-absent rules, as the YAML list that goes under spec.rules
observability-lint generate-rules --prefix oke-utilities --name jwks --service jwks-publisher \
    --title "JWKS Publisher" --cadence "every 10 minutes" --absent-window 1h

# a dashboard for a service that runs on a schedule (no auto-refresh, every row 24 columns wide)
observability-lint generate-dashboard --uid oke-jwks-publisher --title "JWKS Publisher" \
    --service jwks-publisher --run-span jwks_publisher.run --cadence "every 10 minutes" > observability/dashboards/jwks-publisher.json

# a dashboard for a web service; --client-span gives an outgoing call (a mail send, a weather API) its own row, and
# --edge-span adds an Edge row of what the ingress saw for the app (see below)
observability-lint generate-dashboard --kind web --uid shop --title "Shop" --service shop \
    --client-span shop.mail.send --edge-span "ingress shop" > observability/dashboards/shop.json
```

`--latency-threshold 1s` (with `--latency-span NAME` to measure one span, else the service's SERVER spans) adds a third
rule, `<prefix>-<name>-span-latency`: it fires when the p95 duration over `--success-window` is above the threshold. It
stays quiet under 10 calls in the window, where one slow call would be the whole p95, and a threshold over 15s is
refused, because the collector's duration buckets stop there and could never reach it.

The span-success rule fires when under 99% of the service's spans ended without error over `--success-window` (30m).
The spans-absent rule fires when `absent_over_time` finds no span for `--absent-window`, which must be longer than the
service's cadence; the span-success rule cannot see that case, because span metrics expire 30 minutes after the last
span and an empty result reads as healthy. Both use `noDataState: OK` (for spans-absent an empty result is the healthy
one), `for: 0s`, notify Discord, and refuse a uid over 40 bytes. What `generate` prints passes `check`.

`--dashboard-uid UID` links each rule to a panel of that dashboard (`--dashboard-kind web|scheduled`, whichever
`generate-dashboard --kind` built it, default scheduled): the rule gets the Grafana `__dashboardUid__` and `__panelId__`
annotations, so the alert pages open the panel and the panel marks the rule's state changes. Success opens the success-rate
stat, spans-absent the panel that shows the gap (requests by route, or the run duration) and latency the duration chart. The
ids are positions in what `generate-dashboard` builds, so a dashboard edited since needs the ids checked, which `check` does
(below).

`check` also reads those two annotations on every rule: both must be set together (Grafana refuses a rule with one, and
the whole group with it), and a link to a dashboard of this repo must name a panel id the dashboard has. A link to a
dashboard that is not in `observability/dashboards` is a warning, since it may live elsewhere.

The web dashboard counts a request as a SERVER span and a success as an HTTP status under 500, so a visitor's 404 is not
the site failing (the collector sets that status code on the span, whichever HTTP semantic convention the service uses).
Smoke probes are requests and are counted, because on a quiet site they are most of the traffic. It shows a week of
history, because a small site has few requests an hour, and its rate panels use increases over an hour rather than a 5m rate.

`--edge-span` adds an Edge row after the client-span rows: the share of requests that did not end in a 5xx, the request
count, the 5xx count and the p95 duration, then requests by status and duration, all read from the span metrics of
another service (`--edge-service`, default `ingress-nginx`) under that span name. It shows what never reached a pod, such
as a 502 while a deployment rolls, which the app's own spans cannot. The span belongs to that service, not to the repo, so
declare it under `external_spans` in `observability/lint.yaml` (see above) or `check` fails on the name.

## Use

It is not on PyPI; install it from its release tag:

```bash
pip install "git+https://github.com/tnoff/observability-lint@v0.6.0"
observability-lint check .
```

The manifest is read as plain YAML. This tool does not import otel-contract, so it installs on its own and runs
in the CI of a repo that is not Python.

See [DEVELOPMENT.md](DEVELOPMENT.md) to work on it.
