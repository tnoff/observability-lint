# Changelog

## [0.19.0] - 2026-12-30

### Changed

- Added an opt-in catalog check. A repo that sets `catalog: {enabled: true}` in `observability/lint.yaml` has its alert rules and manifests checked against its own `catalog-info.yaml`: a Component missing its `type`, `system`, `owner` or `lifecycle`; a rule with no `system` or `component` label; a rule whose `component` is a library (it has no workload to alert on, and the message names the Component that depends on it); a rule whose `component` is in the file but belongs to another system than the rule's `system` label; a rule whose `folderRef` is not `system-<system>`; and a manifest `component` the file does not define. Findings are warnings unless `catalog.level` is `error`, `catalog.file` names another file than `catalog-info.yaml`, a label that is a template is not judged, and a Component the repo's file does not define is not judged either, since only the cluster-wide check can see the rest of the catalog. Off by default, so no repo changes until it opts in.

## [0.18.0] - 2026-12-30

### Changed

- The uid Grafana generated for Loki (`P8E80F9AEF21F6940`) is no longer accepted as a LogQL datasource: docker-apps no longer provisions it and every dashboard, library panel and alert rule in the tnoff repositories names `loki`. A query that still names the old uid fails with `datasource 'P8E80F9AEF21F6940' is not one of loki, mimir, tempo`.

## [0.17.0] - 2026-12-29

### Changed

- Loki's datasource uid is `loki` (it was the uid Grafana generated for it, `P8E80F9AEF21F6940`), like `mimir` and `tempo`: the check accepts it as a LogQL datasource and the generated dashboards use it. The old uid is still accepted so a repository can move its references and bump this check in either order; it will be dropped once docker-apps no longer provisions it.

## [0.16.1] - 2026-12-29

### Changed

- A metric that several manifests declare is one entry whose labels and label values are the union of all of them; the last manifest read used to replace the others. A repository with one manifest per pod (every discord-bot pod declares `worker_healthy`, `server_up` and `queue_depth` with its own workers, servers and queues) failed every dashboard whose pod was not read last, with `is not one of` followed by that pod's values. A label with no `values` in any manifest stays open.

## [0.16.0] - 2026-12-27

### Changed

- The check reads library panels: the queries of `library-panels/*.json` are checked like a dashboard panel's, a library panel file with no `name` or no `type` fails (the Operator names a library panel from the model's name, not its title, and an unnamed one cannot be embedded), and a dashboard panel that embeds a library panel needs both its `uid` and its `name`.

## [0.15.1] - 2026-12-27

### Changed

- Reconcile no longer reports a span attribute that only the manifest's ignored scopes set. Tempo's tag list covers every scope a service emits and takes no account of the trace filter, so each undeclared tag is now looked for with a search in the spans that are kept; a service whose manifest ignores no scope is read as before.

## [0.15.0] - 2026-12-26

### Changed

- `check --no-manifests` checks a folder that has no telemetry.yaml because it only reads other components' telemetry, such as a system dashboard: layout, uids, panel links and datasources, but not its queries against a manifest. Without the flag, a folder with no manifest still fails, and the message now names the flag.

## [0.14.0] - 2026-12-24

### Changed

- `reconcile --manifest FILE --service NAME --mimir URL --tempo URL` compares a manifest with what the backends hold for its service, and only reads. It reports the metrics, labels and label values Mimir has that the manifest does not declare (and the other way round), the spans and span attributes Tempo has that it does not declare, leaves out the scopes the manifest ignores, and treats a metric the service stopped emitting as a note rather than drift.

## [0.13.0] - 2026-12-24

### Changed

- `check` now checks the metrics a PromQL query reads against the manifests: when any manifest declares a metric, every other metric a query names must be declared, with the labels its matchers and `by`/`on` clauses use and, for a label with `values`, the values it matches. A histogram is declared once and its `_bucket`, `_count` and `_sum` series resolve to it. `check --folder DIR` reads `dashboards/`, `alerts/`, `lint.yaml` and the manifests from another folder than `observability/`, so a repo can check an `observability/platform/` of hand-written manifests.

## [0.12.0] - 2026-12-23

### Changed

- `generate-rules` takes `--dashboard-uid` (and `--dashboard-kind web|scheduled`) and then links each rule to a panel of that dashboard with Grafana's `__dashboardUid__` and `__panelId__` annotations, so the alert pages open the panel and the panel shows the rule's state changes. `check` now fails a rule that sets only one of the two annotations, or links to a panel id its dashboard in `observability/dashboards` does not have, and warns on a link to a dashboard that is not in the folder.

## [0.11.0] - 2026-12-23

### Changed

- feat: generate-rules --latency-threshold adds a latency rule, the p95 duration of the server spans or of --latency-span

## [0.10.0] - 2026-12-23

### Changed

- feat: generate-dashboard --kind web takes --edge-span, an Edge row of what the ingress saw for the app

## [0.9.0] - 2026-12-22

### Changed

- feat: external_spans in observability/lint.yaml declares spans of another service that a repo's queries may read

## [0.8.0] - 2026-12-22

### Changed

- feat: generate-dashboard --kind web prints a dashboard for a web service, with a row per outgoing-call span

## [0.7.0] - 2026-12-22

### Changed

- Added `generate-rules`, which prints the span-success and spans-absent alert rules of a service, and `generate-dashboard`, which prints a dashboard for a service that runs on a schedule, so apps stop copying them by hand. The spans-absent rule uses `absent_over_time` over a window longer than the cadence, to catch an app whose spans stop arriving, which the span-success rule reads as healthy. What they print passes `check`.

## [0.6.0] - 2026-12-21

### Changed

- `check` now fails a `GrafanaAlertRuleGroup` rule or a dashboard whose `uid` is longer than 40 bytes, which the Grafana Operator rejects for the whole group. It also checks each dashboard's grid by grouping panels on `gridPos.y`, including the panels inside a collapsed `row`: panels in a row that overlap or leave a gap are an error, and a row that does not add up to 24 columns is a warning that says what equal widths would be (12 each for two panels, 8 for three, 6 for four). A tall panel counts towards the rows it spans, so a stack beside it is not a gap. Folder uids are not checked yet, since no folder file is read.

## [0.5.0] - 2026-12-20

### Changed

- `check` now fails a span-metric query whose exact `span_name="..."` is not a span any manifest in the repo declares, which is how a misspelled or renamed span left an alert silent. Regexes and variables are not checked, and nothing is checked when no manifest declares a span. The README's install line was also wrong: observability-lint is not on PyPI, so `pipx run observability-lint` failed; it installs from its release tag with `pip install "git+https://github.com/tnoff/observability-lint@v0.5.0"`.

## [0.4.0] - 2026-12-20

### Changed

- `check` now fails a query whose datasource is not one of the three docker-apps provides (uids `mimir`, `tempo` and Loki's; more can be added under `datasources:` in `observability/lint.yaml`; built-ins and variables are skipped), and warns when a service with SERVER or CONSUMER spans in its manifest has no alert rule that names it. The warning needs `service:` or `services:` in the manifest and is skipped for a repo with no `observability/` folder.

## [0.3.0] - 2026-12-20

### Changed

- `check` now checks the span metrics a query reads. `observability/lint.yaml` says whether the collector's span metrics are on (`span_metrics.enabled`) and may override the metric names and labels it assumes (`prefix`, `metrics`, `labels`, `extra_labels`, with the `spanmetrics` connector's names as the defaults). A query that reads a metric or label that does not exist, a `span_kind` or `status_code` value no series carries, or groups by a label span metrics lack, now fails; a `service_name` that no manifest declares is a warning. PromQL is read at the selector level only. The exit status is 1 when a check fails.
- `check` now reads the queries out of `observability/`: the targets and template variables of every dashboard in `dashboards/*.json`, and the data queries of every `GrafanaAlertRuleGroup` in `alerts/*.yaml` (server-side expressions are skipped). It reports how many it found; checking them against the manifests follows.
- Added the repository scaffold: an `observability-lint check PATH` command that finds the `telemetry.yaml` manifests under a path and counts the metrics, spans and loggers they declare. The checks of `observability/` follow.

