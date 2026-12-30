"""Command line entry point: ``observability-lint check [PATH]``."""
import argparse
import json
import sys
from pathlib import Path

from observability_lint import catalog, checks, config, generate, layout, manifests, queries, reconcile


def build_parser() -> argparse.ArgumentParser:
    """The argument parser."""
    parser = argparse.ArgumentParser(prog="observability-lint", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    check = commands.add_parser("check", help="check the manifests and the observability/ folder under PATH")
    check.add_argument("path", nargs="?", default=".", type=Path, help="the repo root (default: .)")
    check.add_argument("--folder", default="observability", type=Path,
                       help="the folder under PATH with dashboards/, alerts/ and lint.yaml (default: observability); "
                            "with another folder, the manifests are read from under it too")
    check.add_argument("--no-manifests", action="store_true",
                       help="the folder has no telemetry.yaml because it only reads other components' telemetry (a system folder): "
                            "check its layout, uids, panel links and datasources, but not its queries against any manifest")
    live = commands.add_parser("reconcile", help="compare a manifest with the metrics and spans the backends hold for its service")
    live.add_argument("--manifest", required=True, type=Path, help="the telemetry.yaml to compare")
    live.add_argument("--service", help="the service name in the backends (the metrics' job, the spans' service.name); default: the manifest's `service`")
    live.add_argument("--mimir", help="Mimir's base URL, e.g. http://localhost:9009; without it metrics are not compared")
    live.add_argument("--tempo", help="Tempo's base URL, e.g. http://localhost:3200; without it spans are not compared")
    live.add_argument("--window", default="24h", help="how far back counts as emitted, e.g. 24h or 7d (default: 24h)")
    rules = commands.add_parser("generate-rules", help="print the span-success and spans-absent alert rules of a service as YAML, and a latency rule with --latency-threshold")
    rules.add_argument("--prefix", required=True, help="the repo's rule uid prefix, e.g. oke-utilities")
    rules.add_argument("--name", required=True, help="the app's short name in the uids, e.g. jwks")
    rules.add_argument("--service", required=True, help="the span metrics' service_name")
    rules.add_argument("--title", required=True, help="the app's name in the rule titles, e.g. 'JWKS Publisher'")
    rules.add_argument("--cadence", required=True, help="how often it runs, in words: 'every 10 minutes'")
    rules.add_argument("--absent-window", required=True, help="no span for this long fires the absent rule; longer than the cadence, e.g. 1h")
    rules.add_argument("--success-window", default="30m", help="the span-success rule's look-back (default: 30m)")
    rules.add_argument("--latency-threshold", default="", help="also print a latency rule: p95 duration over the success window above this, e.g. 1s (at most 15s)")
    rules.add_argument("--latency-span", default="", help="the span the latency rule measures (default: the service's SERVER spans)")
    rules.add_argument("--dashboard-uid", default="", help="link each rule to a panel of this dashboard (the alert pages open it, the panel shows the rule's state)")
    rules.add_argument("--dashboard-kind", choices=["scheduled", "web"], default="scheduled", help="which generate-dashboard --kind built that dashboard (default: scheduled)")
    dashboard = commands.add_parser("generate-dashboard", help="print a dashboard for a scheduled service or a web service as JSON")
    dashboard.add_argument("--kind", choices=["scheduled", "web"], default="scheduled", help="scheduled (default) needs --run-span and --cadence; web takes --client-span")
    dashboard.add_argument("--uid", required=True, help="the dashboard uid, at most 40 bytes")
    dashboard.add_argument("--title", required=True, help="the dashboard title and the app's name in descriptions")
    dashboard.add_argument("--service", required=True, help="the span metrics' service_name")
    dashboard.add_argument("--run-span", help="scheduled: the span that covers one whole run")
    dashboard.add_argument("--cadence", help="scheduled: how often it runs, in words: 'every 10 minutes'")
    dashboard.add_argument("--client-span", action="append", default=[], help="web: an outgoing-call span to give its own row; repeat for more")
    dashboard.add_argument("--edge-span", help="web: the span the ingress names after this app (e.g. 'ingress shop'); adds an Edge row")
    dashboard.add_argument("--edge-service", default="ingress-nginx", help="web: the service that emits --edge-span (default: ingress-nginx)")
    dashboard.add_argument("--description", default="", help="the dashboard's description")
    return parser


def _generate(args) -> int:
    """Print what ``generate-rules`` or ``generate-dashboard`` builds; a bad value is exit status 2."""
    try:
        if args.command == "generate-rules":
            built = generate.span_rules(args.prefix, args.name, args.service, args.title, args.cadence, args.absent_window, args.success_window,
                                       args.latency_threshold, args.latency_span, args.dashboard_uid, args.dashboard_kind)
            print(generate.rules_yaml(built), end="")
        elif args.kind == "web":
            if args.run_span or args.cadence:
                raise ValueError("--run-span and --cadence are for --kind scheduled")
            built = generate.web_dashboard(args.uid, args.title, args.service, args.description, tuple(args.client_span),
                                           args.edge_span or "", args.edge_service)
            print(json.dumps(built, indent=2))
        else:
            if not (args.run_span and args.cadence):
                raise ValueError("--kind scheduled needs --run-span and --cadence")
            if args.client_span or args.edge_span:
                raise ValueError("--client-span and --edge-span are for --kind web")
            built = generate.scheduled_dashboard(args.uid, args.title, args.service, args.run_span, args.cadence, args.description)
            print(json.dumps(built, indent=2))
    except ValueError as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    return 0


def _reconcile(args) -> int:
    """Run ``reconcile``: 1 when the service emits what no manifest declares, 2 when it cannot run."""
    manifest = manifests.load(args.manifest)
    service = args.service or manifest.get("service")
    if not service or not (args.mimir or args.tempo):
        print("error: reconcile needs --service (or a `service:` in the manifest) and --mimir or --tempo", file=sys.stderr)
        return 2
    try:
        report = reconcile.run(reconcile.http_get, manifest, service, {"mimir": args.mimir, "tempo": args.tempo},
                               reconcile.seconds(args.window))
    except (RuntimeError, ValueError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    for label, found in (("FAIL", report.errors), ("warning", report.warnings), ("note", report.notes)):
        for line in found:
            print(f"{label}: {line}")
    print(f"{service}: {len(report.errors)} error(s), {len(report.warnings)} warning(s), {len(report.notes)} note(s)")
    return 1 if report.errors else 0


def _judge(found_queries: list, settings, loaded: list, structural: bool = False) -> tuple[list, list]:
    """Every query through the datasource check, and unless ``structural`` through the span-metric and metric checks."""
    known = manifests.names(loaded)
    services, declared = manifests.services(loaded), manifests.metrics(loaded)
    errors, warnings = [], []
    for query in found_queries:
        results = [checks.check_datasource(query, settings)]
        if not structural:
            results += [checks.check_span_metrics(query, settings, services, known["spans"]), checks.check_metrics(query, settings, declared)]
        for result in results:
            errors += result[0]
            warnings += result[1]
    return errors, warnings


def _check(args) -> int:
    """Run ``check``: 1 when something failed, 2 when lint.yaml is wrong."""
    searched = args.path if args.folder == config.FOLDER else args.path / args.folder
    found = [] if args.no_manifests else manifests.find(searched)
    if not found and not args.no_manifests:
        print(f"no {manifests.MANIFEST} under {searched} (--no-manifests if it only reads other components' telemetry)", file=sys.stderr)
        return 1
    loaded = [manifests.load(path) for path in found]
    known = manifests.names(loaded)
    if loaded:
        print(f"{len(found)} manifest(s): " + ", ".join(f"{len(known[section])} {section}" for section in manifests.SECTIONS))
    try:
        settings = config.load(args.path, args.folder)
    except ValueError as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    found_queries = queries.read(args.path, args.folder)
    print(f"{len(found_queries)} quer(ies) in {args.folder}/")
    errors, warnings = layout.read(args.path, args.folder)
    judged = _judge(found_queries, settings, loaded, args.no_manifests)
    errors, warnings = errors + judged[0], warnings + judged[1]
    if loaded and (args.path / args.folder).is_dir():  # a repo that has not onboarded yet has no alerts to ask for
        warnings += checks.check_error_rates(manifests.serving_services(loaded), found_queries)[1]
    if settings.catalog.enabled:
        found = catalog.check(args.path, args.folder, settings.catalog, loaded)
        if settings.catalog.level == "error":
            errors = errors + found
        else:
            warnings = warnings + found
    for warning in warnings:
        print(f"warning: {warning}")
    for error in errors:
        print(f"FAIL: {error}")
    return 1 if errors else 0


def main(argv: list[str] | None = None) -> int:
    """Run the command; the exit status is 0 when nothing failed."""
    args = build_parser().parse_args(argv)
    if args.command == "reconcile":
        return _reconcile(args)
    if args.command != "check":
        return _generate(args)
    return _check(args)
