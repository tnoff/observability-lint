"""Command line entry point: ``observability-lint check [PATH]``."""
import argparse
import sys
from pathlib import Path

from observability_lint import manifests, queries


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
    known = manifests.names([manifests.load(path) for path in found])
    print(f"{len(found)} manifest(s): " + ", ".join(f"{len(known[section])} {section}" for section in manifests.SECTIONS))
    print(f"{len(queries.read(args.path))} quer(ies) in observability/")
    return 0
