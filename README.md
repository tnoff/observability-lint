# observability-lint

Lints a repo's `observability/` folder (Grafana dashboards and alert rules) against the `telemetry.yaml`
manifests the repo ships, so a renamed span, metric or label cannot leave a panel blank or an alert silent.
It is part of the plan in [tnoff/docker-apps#2341](https://github.com/tnoff/docker-apps/issues/2341).

**Status: early.** `check` reads the queries in `observability/` and checks the span metrics they use (below). More
checks arrive in following changes:

- every metric, span, logger and label named in a PromQL, LogQL or TraceQL selector exists in a manifest;
- a label used in `by()` or as a dashboard variable is bounded;
- a service with SERVER or CONSUMER spans has an error-rate rule (a warning);
- the datasource uids are ones docker-apps provides.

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

## Use

It is not on PyPI; install it from its release tag:

```bash
pip install "git+https://github.com/tnoff/observability-lint@v0.5.0"
observability-lint check .
```

The manifest is read as plain YAML. This tool does not import otel-contract, so it installs on its own and runs
in the CI of a repo that is not Python.

See [DEVELOPMENT.md](DEVELOPMENT.md) to work on it.
