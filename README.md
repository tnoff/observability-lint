# observability-lint

Lints a repo's `observability/` folder (Grafana dashboards and alert rules) against the `telemetry.yaml`
manifests the repo ships, so a renamed span, metric or label cannot leave a panel blank or an alert silent.
It is part of the plan in [tnoff/docker-apps#2341](https://github.com/tnoff/docker-apps/issues/2341).

**Status: scaffold.** Today `check` finds the manifests under a path and counts what they declare. The checks of
`observability/` against them arrive in the following changes:

- every metric, span, logger and label named in a PromQL, LogQL or TraceQL selector exists in a manifest;
- a label used in `by()` or as a dashboard variable is bounded;
- a service with SERVER or CONSUMER spans has an error-rate rule (a warning);
- the datasource uids are ones docker-apps provides.

## Use

```bash
pipx run observability-lint check .
```

The manifest is read as plain YAML. This tool does not import otel-contract, so it installs on its own and runs
in the CI of a repo that is not Python.

See [DEVELOPMENT.md](DEVELOPMENT.md) to work on it.
