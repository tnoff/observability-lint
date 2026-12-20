# Changelog

## [0.4.0] - 2026-12-20

### Changed

- `check` now fails a query whose datasource is not one of the three docker-apps provides (uids `mimir`, `tempo` and Loki's; more can be added under `datasources:` in `observability/lint.yaml`; built-ins and variables are skipped), and warns when a service with SERVER or CONSUMER spans in its manifest has no alert rule that names it. The warning needs `service:` or `services:` in the manifest and is skipped for a repo with no `observability/` folder.

## [0.3.0] - 2026-12-20

### Changed

- `check` now checks the span metrics a query reads. `observability/lint.yaml` says whether the collector's span metrics are on (`span_metrics.enabled`) and may override the metric names and labels it assumes (`prefix`, `metrics`, `labels`, `extra_labels`, with the `spanmetrics` connector's names as the defaults). A query that reads a metric or label that does not exist, a `span_kind` or `status_code` value no series carries, or groups by a label span metrics lack, now fails; a `service_name` that no manifest declares is a warning. PromQL is read at the selector level only. The exit status is 1 when a check fails.
- `check` now reads the queries out of `observability/`: the targets and template variables of every dashboard in `dashboards/*.json`, and the data queries of every `GrafanaAlertRuleGroup` in `alerts/*.yaml` (server-side expressions are skipped). It reports how many it found; checking them against the manifests follows.
- Added the repository scaffold: an `observability-lint check PATH` command that finds the `telemetry.yaml` manifests under a path and counts the metrics, spans and loggers they declare. The checks of `observability/` follow.

