"""Command line entry point: ``observability-lint check [PATH]``."""
import argparse
import sys
from pathlib import Path

from observability_lint import checks, config, layout, manifests, queries


def build_parser() -> argparse.ArgumentParser:
    """The argument parser."""
    parser = argparse.ArgumentParser(prog="observability-lint", description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    check = commands.add_parser("check", help="check the manifests under PATH (checks of observability/ come next)")
    check.add_argument("path", nargs="?", default=".", type=Path, help="the repo root (default: .)")
    return parser


def main(argv: list[str] | None = None) -> int:
    """Run the command; the exit status is 0 when nothing failed."""
    args = build_parser().parse_args(argv)
    found = manifests.find(args.path)
    if not found:
        print(f"no {manifests.MANIFEST} under {args.path}", file=sys.stderr)
        return 1
    loaded = [manifests.load(path) for path in found]
    known = manifests.names(loaded)
    print(f"{len(found)} manifest(s): " + ", ".join(f"{len(known[section])} {section}" for section in manifests.SECTIONS))
    try:
        settings = config.load(args.path)
    except ValueError as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    found_queries = queries.read(args.path)
    print(f"{len(found_queries)} quer(ies) in observability/")
    services = manifests.services(loaded)
    errors, warnings = layout.read(args.path)
    for query in found_queries:
        for result in (checks.check_datasource(query, settings), checks.check_span_metrics(query, settings, services, known["spans"])):
            errors += result[0]
            warnings += result[1]
    if (args.path / "observability").is_dir():  # a repo that has not onboarded yet has no alerts to ask for
        warnings += checks.check_error_rates(manifests.serving_services(loaded), found_queries)[1]
    for warning in warnings:
        print(f"warning: {warning}")
    for error in errors:
        print(f"FAIL: {error}")
    return 1 if errors else 0
