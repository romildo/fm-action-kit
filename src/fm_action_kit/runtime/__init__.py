"""Allowlisted helper dispatch and compilation into portable command arguments."""

from __future__ import annotations

import argparse
import sys
from collections.abc import Callable
from dataclasses import dataclass
from types import MappingProxyType

from ..model import Action, Command, Context, Helper, RefArgument, Reference
from .duplicate import DEFAULT_NAMING, NAMING_STRATEGIES, DuplicateError
from .duplicate import duplicate as duplicate_item

EXECUTABLE = "fm-action-kit"


class HelperDefinitionError(ValueError):
    """A catalog helper is not registered or has an unsupported signature."""


@dataclass(frozen=True, slots=True)
class HelperSpec:
    description: str
    compile: Callable[[Action, Helper, bool], Command]
    configure: Callable[[argparse.ArgumentParser], None]
    execute: Callable[[argparse.Namespace], int]
    transport_refs: tuple[Reference, ...]
    selection_parent_guard: bool = False


def _compile_duplicate(action: Action, run: Helper, selection_parent_cwd: bool) -> Command:
    if run.args != (RefArgument(Reference.SELECTION_PATH),):
        raise HelperDefinitionError("Duplicate requires exactly one unprefixed selection.path")
    if any(
        not clause.count.exact_one or clause.contexts != (Context.SELECTION,)
        or clause.schemes != ("file",)
        for clause in action.match
    ):
        raise HelperDefinitionError("Duplicate requires one selected item on the file scheme")
    flags = ("--selection-parent-cwd",) if selection_parent_cwd else ()
    # Use the full selection so the helper's one-argument parser also refuses
    # a multi-item invocation if the native count filter is bypassed.
    return Command(EXECUTABLE, ("run-helper", run.name, *flags, "--",
                                RefArgument(Reference.SELECTION_PATHS)))


def _configure_duplicate(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--selection-parent-cwd", action="store_true",
                        help="Require Thunar's selection working-directory contract")
    parser.add_argument(
        "--naming", choices=NAMING_STRATEGIES, default=DEFAULT_NAMING,
        help="Destination naming strategy (default: %(default)s)",
    )
    parser.add_argument("path", help="Path to copy, without dereferencing its final symlink")


def _run_duplicate(args: argparse.Namespace) -> int:
    try:
        result = duplicate_item(
            args.path, naming=args.naming, selection_parent_cwd=args.selection_parent_cwd,
        )
    except (DuplicateError, OSError, RecursionError) as exc:
        print(f"fm-action-kit: duplicate: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("fm-action-kit: duplicate: interrupted", file=sys.stderr)
        return 130
    print(result)
    return 0


# A new runtime helper must supply its own compiler, parser and handler;
# merely naming a helper in YAML cannot invoke a program or import a module.
REGISTERED_HELPERS = MappingProxyType({
    "duplicate": HelperSpec(
        "Create a timestamped or numbered sibling copy of one local item",
        _compile_duplicate, _configure_duplicate, _run_duplicate,
        (Reference.SELECTION_PATHS,), selection_parent_guard=True,
    ),
})


def execution_dependencies(action: Action) -> tuple[str, ...]:
    """The packaged dispatcher is an implicit dependency of helper actions."""
    if isinstance(action.run, Helper):
        return tuple(dict.fromkeys((EXECUTABLE, *action.executables)))
    return action.executables


def helper_transport_refs(run: Helper) -> tuple[Reference, ...]:
    spec = REGISTERED_HELPERS.get(run.name)
    return spec.transport_refs if spec else ()


def compile_helper(action: Action, *, selection_parent_cwd: bool = False) -> Command:
    """Compile only known signatures. A YAML helper is not an executable name."""
    run = action.run
    spec = REGISTERED_HELPERS.get(run.name) if isinstance(run, Helper) else None
    if not isinstance(run, Helper) or spec is None:
        raise HelperDefinitionError("Helper is not implemented or registered")
    if selection_parent_cwd and not spec.selection_parent_guard:
        raise HelperDefinitionError("Helper does not implement the selection working-directory guard")
    return spec.compile(action, run, selection_parent_cwd)


def add_helper_parsers(parser: argparse.ArgumentParser) -> None:
    sub = parser.add_subparsers(dest="helper", required=True)
    for name, spec in REGISTERED_HELPERS.items():
        child = sub.add_parser(name, help=spec.description)
        spec.configure(child)
        child.set_defaults(helper_handler=spec.execute)
