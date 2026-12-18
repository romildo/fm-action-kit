"""CLI for explicit user-configuration management."""

from __future__ import annotations

import argparse
import shutil
import sys
from contextlib import nullcontext
from pathlib import Path

from ..backends import BackendError
from ..loader import CatalogError, load_catalog
from ..runtime import execution_dependencies
from . import load_ownership, locations, plan, plan_unmanage, status
from .files import ManagementError, check_state, locked
from .transaction import apply, recover

COMMANDS = ("install", "update", "uninstall", "unmanage", "status", "recover")


def add_parsers(sub, backend_choices) -> None:
    descriptions = {
        "install": "Install compatible per-user actions",
        "update": "Update or repair previously managed actions",
        "uninstall": "Remove explicitly selected managed actions",
        "unmanage": "Relinquish ownership without modifying native configuration",
        "status": "Inspect managed actions without modifying configuration",
        "recover": "Roll back an interrupted management transaction",
    }
    for command in COMMANDS:
        child = sub.add_parser(command, help=descriptions[command])
        child.add_argument("--backend", required=True, choices=backend_choices)
        if command != "status":
            child.add_argument("--dry-run", action="store_true", help="Preview without writing")
        if command in ("update", "uninstall"):
            child.add_argument("--force", action="store_true",
                               help="Allow modification of locally edited managed entries only")
        if command in ("install", "update"):
            child.add_argument("--catalog", type=Path, help="Custom catalog (default: bundled)")
            child.add_argument("--action", action="append", help="Action ID (repeatable)")
            child.add_argument("--allow-missing-dependencies", action="store_true",
                               help="Install even when required executables are unavailable")
            if command == "install":
                child.add_argument("--strict", action="store_true",
                                   help="Fail if any requested action is skipped")
        elif command in ("uninstall", "unmanage"):
            group = child.add_mutually_exclusive_group(required=True)
            group.add_argument("--action", action="append", help="Managed action ID (repeatable)")
            group.add_argument("--all", action="store_true",
                               help="Select all managed actions")


def _generation(args, backend, ownership):
    catalog = load_catalog(args.catalog)
    ids = tuple(dict.fromkeys(args.action or ()))
    if args.command == "update":
        ids = ids or tuple(ownership.actions)
        if not set(ids) <= ownership.actions.keys():
            raise ManagementError(f"Not managed: {', '.join(sorted(set(ids) - ownership.actions.keys()))}")
    if ids or args.command == "update":
        try:
            actions = tuple(catalog.get(i) for i in ids)
        except KeyError as exc:
            raise ManagementError(f"Unknown action ID: {exc.args[0]}") from exc
    else:
        actions = catalog.actions
    # Assess every requested action, including those with absent dependencies.
    result = backend.generate(actions)
    skipped = set(result.skipped_action_ids)
    for assessment in result.assessments:
        for diagnostic in assessment.diagnostics:
            print(f"{diagnostic.severity}: {assessment.action_id}:{diagnostic.location}: "
                  f"[{diagnostic.code.value}] {diagnostic.message}", file=sys.stderr)
    available = []
    for action in actions:
        if action.id in skipped:
            continue
        missing = [exe for exe in execution_dependencies(action) if shutil.which(exe) is None]
        if missing:
            print(f"warning: {action.id}: missing executables: {', '.join(missing)}",
                  file=sys.stderr)
            if not args.allow_missing_dependencies:
                skipped.add(action.id)
                continue
        available.append(action)
    if skipped:
        print(f"Skipped: {', '.join(sorted(skipped))}", file=sys.stderr)
        if args.command == "update" or args.action or getattr(args, "strict", False):
            raise ManagementError("Requested actions cannot all be installed; no changes made")
    if not available and actions:
        raise ManagementError("No compatible actions with available dependencies")
    return backend.generate(available) if skipped else result


def run(args: argparse.Namespace, backends: dict) -> int:
    try:
        force = getattr(args, "force", False)
        if args.command == "update" and force and not args.action:
            raise ManagementError("update --force requires an explicit --action selection")
        loc = locations(args.backend)
        check_state(loc.state)
        dry = getattr(args, "dry_run", False)
        print(f"Target: {loc.target}")
        with nullcontext() if dry or args.command == "status" else locked(loc.state):
            if args.command == "recover":
                backup, paths = recover(loc, dry_run=dry)
                if backup is None:
                    print("No interrupted transaction.")
                else:
                    for path in paths:
                        print(f"{'Would restore' if dry else 'Restored'}: {path}")
                    print(f"{'Would clear' if dry else 'Cleared'} pending transaction; backup: {backup}")
                return 0
            ownership = load_ownership(loc)
            if args.command == "status":
                rows = status(loc, ownership)
                for action_id, state in rows:
                    print(f"{action_id}\t{state}")
                if not rows:
                    print("No managed actions.")
                return 0
            if args.command in ("uninstall", "unmanage"):
                ids = tuple(ownership.actions) if args.all else tuple(dict.fromkeys(args.action))
                if args.command == "unmanage":
                    operation = plan_unmanage(loc, ownership, ids)
                else:
                    operation = plan(loc, ownership, remove=ids, force=force)
            else:
                result = _generation(args, backends[args.backend](), ownership)
                operation = plan(loc, ownership, result=result, force=force)
            for message in operation.messages:
                print(message)
            if dry:
                for change in operation.changes:
                    verb = "remove" if change.after is None else (
                        "create" if change.before is None else "replace"
                    )
                    print(f"Would {verb}: {loc.path_for(change.key)}")
                print("Dry run: no changes made.")
            else:
                backup = apply(loc, operation.changes)
                if backup:
                    print(f"Applied {len(operation.changes)} file change(s). Backup: {backup}")
                else:
                    print("No changes needed.")
        return 0
    except (ManagementError, BackendError, CatalogError, OSError, RecursionError) as exc:
        print(f"fm-action-kit: {args.command}: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("Interrupted.", file=sys.stderr)
        return 130
