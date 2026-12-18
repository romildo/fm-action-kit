"""PCManFM-Qt / libfm-qt 2.4.0 adapter for the DES-EMA action format."""

from __future__ import annotations

import shlex
from collections.abc import Iterable
from dataclasses import dataclass

from ..model import Action, Command, Context, Kind, MatchClause, RefArgument, Reference
from ..runtime import (
    REGISTERED_HELPERS,
    HelperDefinitionError,
    compile_helper,
    execution_dependencies,
)
from .base import Artifact, Backend, BackendError
from .capabilities import BackendCapabilities, Compatibility, Feature
from .desema import Value, literal_percent, localized_fields, serialize_action
from .diagnostics import Diagnostic, DiagnosticCode

# libfm-qt parses counts with atoi into an int and accepts one comparison per
# condition. Leave room for the exclusive upper bound max + 1.
_MAX_COUNT = 2**31 - 2
_MAX_PROFILES = 256

_NATIVE = frozenset({
    Feature.MATCH_ALTERNATIVES,
    Feature.SELECTION_CONTEXT,
    Feature.SELECTION_AND_BACKGROUND,
    Feature.COUNT_EXACT,
    Feature.COUNT_ANY,
    Feature.COUNT_MINIMUM,
    Feature.COUNT_MAXIMUM,
    Feature.COUNT_RANGE,
    Feature.KIND_FILES,
    Feature.KIND_DIRECTORIES,
    Feature.KIND_ANY,
    Feature.LOCAL_SCHEME,
    Feature.SCHEME_LIST,
    Feature.MIME_TYPES,
    Feature.MIME_WILDCARDS,
    Feature.FILENAME_PATTERNS,
    Feature.SINGLE_DEPENDENCY,
    Feature.MULTIPLE_DEPENDENCIES,
    Feature.DIRECT_COMMAND,
    Feature.HELPER_COMMAND,
    Feature.LITERAL_ARGUMENTS,
    Feature.SELECTION_PATH,
    Feature.SELECTION_PATHS,
    Feature.TARGET_DIRECTORY,
    Feature.TARGET_PATHS,
    Feature.PREFIXED_REFERENCE,
    Feature.LOCALIZED_NAME,
    Feature.DESCRIPTION,
    Feature.LOCALIZED_DESCRIPTION,
    Feature.ICON,
})

# libfm-qt executes ShowIfTrue through system() after native matching.
# %F expands to individually shell-quoted complete local paths.
# This is a cheap menu-time check; the helper revalidates before revealing.
_LINK_VISIBILITY = (
    'set -- %F; [ "$#" -gt 0 ] || exit 1; '
    'for _path do [ -L "$_path" ] || exit 1; done'
)
_GUARDED = frozenset({Feature.KIND_SYMLINKS})

_CODES = {
    Reference.SELECTION_PATH: "%f",
    Reference.SELECTION_PATHS: "%F",
    Reference.TARGET_DIRECTORY: "%f",
    # The folder menu passes the displayed directory as its sole effective item.
    Reference.TARGET_PATHS: "%F",
}


@dataclass(frozen=True, slots=True)
class CountPlan:
    global_count: str | None
    profiles: tuple[tuple[int, str], ...]


def _count_options(clause: MatchClause, gate: tuple[str, int] | None) -> tuple[str, ...] | range:
    """One native comparison, or exact-count expansion for an unfactored interval."""
    lo, hi = clause.count.minimum, clause.count.maximum
    if hi == lo:
        return (f"={lo}",)
    if hi is None:
        return (f">{lo - 1}",)
    if lo == 1 or gate == (">", lo - 1):
        return (f"<{hi + 1}",)
    if gate == ("<", hi + 1):
        return (f">{lo - 1}",)
    return range(lo, hi + 1)


def _count_plan(action: Action) -> CountPlan:
    clauses = action.match
    if any(c.count.minimum > _MAX_COUNT or (
        c.count.maximum is not None and c.count.maximum > _MAX_COUNT
    ) for c in clauses):
        raise BackendError("Selection count exceeds the supported libfm-qt integer range")
    # A shared gate can only be a predicate implied by EVERY clause.
    gates: list[tuple[str, int] | None] = [None]
    lower = min(c.count.minimum for c in clauses)
    if lower > 1:
        gates.append((">", lower - 1))
    if all(c.count.maximum is not None for c in clauses):
        upper = max(c.count.maximum for c in clauses if c.count.maximum is not None)
        gates.append(("<", upper + 1))
    # Minimize the number of profiles; ties preserve the simplest plan.
    plans = [
        (sum(len(_count_options(c, gate)) for c in clauses), gate)
        for gate in gates
    ]
    size, gate = min(plans, key=lambda value: value[0])
    if size > _MAX_PROFILES:
        raise BackendError(f"Count intervals require {size} profiles (limit: {_MAX_PROFILES})")
    profiles = tuple(
        (i, f"={option}" if isinstance(option, int) else option)
        for i, clause in enumerate(clauses)
        for option in _count_options(clause, gate)
    )
    return CountPlan(None if gate is None else f"{gate[0]}{gate[1]}", profiles)


def _literal_arg(value: str) -> str:
    # libfm-qt expands percent codes before GLib parses the command line.
    return shlex.quote(literal_percent(value))


def _exec(action: Action) -> str:
    run = action.run
    if not isinstance(run, Command):
        run = compile_helper(action)
    tokens = [_literal_arg(run.executable)]
    first_ref = next((arg.ref for arg in run.args if isinstance(arg, RefArgument)), None)
    # Singular field codes otherwise cause libfm-qt to launch once per item.
    multiple_possible = any(not c.count.exact_one for c in action.match)
    if multiple_possible and (first_ref is None or not first_ref.plural):
        tokens.append("%O")
    for arg in run.args:
        if isinstance(arg, RefArgument):
            if arg.ref not in _CODES:
                raise BackendError(f"Unsupported argument reference: {arg.ref}")
            # Do not quote the macro: libfm-qt already shell-quotes each path.
            # A prefix is a separately quoted fragment of the SAME argument.
            tokens.append((_literal_arg(arg.prefix) if arg.prefix else "") + _CODES[arg.ref])
        else:
            tokens.append(_literal_arg(arg))
    return " ".join(tokens)


def _mime_rules(clause: MatchClause, hoist_files: bool) -> tuple[str, ...]:
    positive = clause.mime_types
    if clause.kind is Kind.DIRECTORIES:
        # libfm-qt's all/allfiles tests isDir(); its negation with a
        # positive rule expresses the exact complement (all directories).
        return (*(positive or ("all/all",)), "!all/allfiles")
    if clause.kind is Kind.FILES and not hoist_files:
        return ("all/allfiles",)
    return positive or ("all/all",)


def _constraint(location: str, message: str, feature: Feature) -> Diagnostic:
    return Diagnostic(
        DiagnosticCode.BACKEND_CONSTRAINT, location, message, Compatibility.UNSUPPORTED, feature
    )


class PcmanfmQtBackend(Backend):
    """Source-verified capabilities for libfm-qt 2.4.0, not the whole DES-EMA draft."""

    def __init__(self) -> None:
        super().__init__(
            BackendCapabilities("pcmanfm-qt", native=_NATIVE, runtime_checks=_GUARDED),
            implemented_runtime_checks=_GUARDED,
        )

    def additional_diagnostics(self, action: Action) -> Iterable[Diagnostic]:
        try:
            _count_plan(action)
        except BackendError as exc:
            yield _constraint("/match", str(exc), Feature.COUNT_RANGE)
        if not isinstance(action.run, Command):
            try:
                compile_helper(action)
            except HelperDefinitionError as exc:
                yield _constraint("/run/helper", str(exc), Feature.HELPER_COMMAND)
        if len(execution_dependencies(action)) > 2:
            yield _constraint(
                "/requires/executables", "At most two independent TryExec checks are representable",
                Feature.MULTIPLE_DEPENDENCIES,
            )
        spec = None if isinstance(action.run, Command) else REGISTERED_HELPERS.get(action.run.name)
        if any(c.kind is Kind.SYMLINKS for c in action.match) and (
            spec is None or not spec.symlink_kind_guard
        ):
            yield _constraint(
                "/match", "Symlink kind validation requires a registered link-aware helper",
                Feature.KIND_SYMLINKS,
            )
        all_files = all(c.kind is Kind.FILES for c in action.match)
        for index, clause in enumerate(action.match):
            path = f"/match/{index}"
            if not clause.count.exact_one:
                # Positive rules are ORed across the whole selection in
                # libfm-qt, not independently for each item.
                for values, key, feature in (
                    (clause.schemes, "schemes", Feature.SCHEME_LIST),
                    (clause.mime_types, "mime_types", Feature.MIME_TYPES),
                    (clause.patterns, "patterns", Feature.FILENAME_PATTERNS),
                ):
                    if len(values) > 1:
                        yield _constraint(
                            f"{path}/{key}",
                            "Multiple positive rules cannot match heterogeneous multi-item selections",
                            feature,
                        )
            if clause.kind is Kind.FILES and clause.mime_types and not all_files:
                yield _constraint(
                    f"{path}/mime_types",
                    "File kind and MIME predicates require a shared file-kind condition",
                    Feature.MIME_TYPES,
                )
            if any(m.startswith("!") or m in {"all/all", "all/allfiles"} for m in clause.mime_types):
                yield _constraint(
                    f"{path}/mime_types", "Negated or pseudo-MIME types are not portable MIME rules",
                    Feature.MIME_TYPES,
                )
            if any(p.startswith("!") or "[" in p for p in clause.patterns):
                yield _constraint(
                    f"{path}/patterns", "Negation and bracket glob expressions are not supported",
                    Feature.FILENAME_PATTERNS,
                )
        if action.description is not None:
            yield Diagnostic(
                DiagnosticCode.PRESENTATION_UNAVAILABLE, "/description",
                "Tooltip is serialized but libfm-qt 2.4.0 does not display it in these menus",
                Compatibility.NATIVE, Feature.DESCRIPTION,
            )
        if action.icon is not None and "/" in action.icon:
            yield Diagnostic(
                DiagnosticCode.PRESENTATION_UNAVAILABLE, "/icon",
                "PCManFM-Qt looks up theme icons; path-like icon value omitted",
                Compatibility.NATIVE, Feature.ICON,
            )

    def _render(self, actions: tuple[Action, ...]) -> Iterable[Artifact]:
        for action in actions:
            yield Artifact(f"fm-action-kit-{action.id}.desktop", self._desktop_entry(action))

    def _desktop_entry(self, action: Action) -> str:
        plan = _count_plan(action)
        entry: dict[str, Value] = localized_fields("Name", action.name)
        if action.description is not None:
            entry.update(localized_fields("Tooltip", action.description, expand_percent=False))
        if action.icon is not None and "/" not in action.icon:
            entry["Icon"] = literal_percent(action.icon)
        # In 2.4.0 both menu classes test TargetContext, not TargetLocation.
        entry["TargetContext"] = True
        entry["TargetLocation"] = any(Context.BACKGROUND in c.contexts for c in action.match)
        dependencies = execution_dependencies(action)
        if dependencies:
            entry["TryExec"] = literal_percent(dependencies[0])
        common_schemes = action.match[0].schemes
        if all(c.schemes == common_schemes for c in action.match):
            entry["Schemes"] = common_schemes
        if plan.global_count is not None:
            entry["SelectionCount"] = plan.global_count
        hoist_files = all(c.kind is Kind.FILES for c in action.match) and any(
            c.mime_types for c in action.match
        )
        if hoist_files:
            entry["MimeTypes"] = ("all/allfiles",)

        command_line = _exec(action)
        profiles = []
        for index, (clause_id, count) in enumerate(plan.profiles, 1):
            clause = action.match[clause_id]
            fields: dict[str, Value] = {
                "Name": "Default profile" if len(plan.profiles) == 1 else f"Profile {index}",
                "SelectionCount": count,
                "MimeTypes": _mime_rules(clause, hoist_files),
            }
            if "Schemes" not in entry:
                fields["Schemes"] = clause.schemes
            if clause.kind is Kind.SYMLINKS:
                fields["ShowIfTrue"] = _LINK_VISIBILITY
            if clause.patterns:
                fields["Basenames"] = clause.patterns
                fields["Matchcase"] = True
            if len(dependencies) == 2:
                fields["TryExec"] = literal_percent(dependencies[1])
            fields["Exec"] = command_line
            profiles.append((f"profile-{index}", fields))
        return serialize_action(entry, profiles)
