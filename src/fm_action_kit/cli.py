"""Validate catalogs, inspect actions, and generate native action files."""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from pathlib import Path

from . import __version__
from .backends import BackendError
from .backends.pcmanfm_qt import PcmanfmQtBackend
from .backends.thunar import ThunarBackend
from .loader import Catalog, CatalogError, load_catalog
from .management import cli as management_cli
from .model import Command
from .output import OutputError, write_artifacts
from .runtime import REGISTERED_HELPERS, add_helper_parsers

_BACKENDS = {"pcmanfm-qt": PcmanfmQtBackend, "thunar": ThunarBackend}


def parser() -> argparse.ArgumentParser:
    root = argparse.ArgumentParser(
        prog="fm-action-kit",
        description="Validate, inspect, and generate portable custom actions.",
    )
    root.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = root.add_subparsers(dest="command", required=True)
    for command, description in (
        ("validate", "Validate an entire YAML action catalog"),
        ("list", "List actions in a YAML action catalog"),
    ):
        child = sub.add_parser(command, help=description)
        child.add_argument("--catalog", type=Path, help="Custom catalog directory (default: bundled)")
        if command == "list":
            child.add_argument("--locale", default="en", help="Menu-label locale (default: en)")
    generate = sub.add_parser("generate", help="Generate native action files")
    generate.add_argument("--backend", required=True, choices=sorted(_BACKENDS))
    generate.add_argument("--output", type=Path, required=True, help="Output directory (no overwrite)")
    generate.add_argument("--catalog", type=Path, help="Custom catalog directory (default: bundled)")
    generate.add_argument("--action", action="append", help="Action ID (repeatable; default: all)")
    generate.add_argument(
        "--strict", action="store_true", help="Fail without writing if any action is skipped"
    )
    management_cli.add_parsers(sub, sorted(_BACKENDS))
    helper = sub.add_parser("run-helper", help="Execute a registered runtime helper")
    add_helper_parsers(helper)
    return root


def main(argv: Sequence[str] | None = None) -> int:
    args = parser().parse_args(argv)
    if args.command == "run-helper":
        return args.helper_handler(args)
    if args.command in management_cli.COMMANDS:
        return management_cli.run(args, _BACKENDS)
    try:
        catalog = load_catalog(args.catalog)
    except (CatalogError, OSError) as exc:
        print(exc, file=sys.stderr)
        return 1
    if args.command == "validate":
        print(f"Validated {len(catalog.actions)} action(s).")
    elif args.command == "list":
        print("ID\tTYPE\tNAME")
        for action in catalog.actions:
            if isinstance(action.run, Command):
                kind = "command"
            else:
                kind = (
                    "helper (available)" if action.run.name in REGISTERED_HELPERS
                    else "helper (planned)"
                )
            print(f"{action.id}\t{kind}\t{action.name.get(args.locale)}")
    elif args.command == "generate":
        return _generate(args, catalog)
    return 0


def _generate(args: argparse.Namespace, catalog: Catalog) -> int:
    try:
        actions = (
            tuple(catalog.get(action_id) for action_id in dict.fromkeys(args.action))
            if args.action else catalog.actions
        )
    except KeyError as exc:
        print(f"Unknown action ID: {exc.args[0]}", file=sys.stderr)
        return 1

    try:
        result = _BACKENDS[args.backend]().generate(actions)
    except BackendError as exc:
        print(f"Generation failed: {exc}", file=sys.stderr)
        return 1

    for assessment in result.assessments:
        for diagnostic in assessment.diagnostics:
            print(f"{diagnostic.severity}: {assessment.action_id}:{diagnostic.location}: "
                  f"[{diagnostic.code.value}] {diagnostic.message}", file=sys.stderr)
    if result.skipped_action_ids:
        print(f"Skipped: {', '.join(result.skipped_action_ids)}", file=sys.stderr)
        # An explicit request for specific IDs must not silently become a
        # partial export. Whole-catalog generation allows documented omissions.
        if args.strict or args.action:
            print("No files written: requested actions cannot all be generated.", file=sys.stderr)
            return 1
    if not result.artifacts:
        print("No compatible actions to generate.", file=sys.stderr)
        return 1

    try:
        paths = write_artifacts(args.output, result.artifacts)
    except OutputError as exc:
        print(f"Generation output failed: {exc}", file=sys.stderr)
        return 1
    print(f"Generated {len(paths)} file(s) for {args.backend} in {args.output}.")
    if len(paths) != len(result.generated_action_ids):
        print(f"Included {len(result.generated_action_ids)} action(s).")
    return 0
