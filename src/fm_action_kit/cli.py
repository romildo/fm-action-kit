"""Read-only Phase 1 command line interface."""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from pathlib import Path

from . import __version__
from .loader import CatalogError, load_catalog
from .model import Command


def parser() -> argparse.ArgumentParser:
    root = argparse.ArgumentParser(
        prog="fm-action-kit",
        description="Validate and inspect portable custom action definitions.",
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
    return root


def main(argv: Sequence[str] | None = None) -> int:
    args = parser().parse_args(argv)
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
            kind = "command" if isinstance(action.run, Command) else "helper (planned)"
            print(f"{action.id}\t{kind}\t{action.name.get(args.locale)}")
    return 0
