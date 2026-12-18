"""Thunar 4.20.6 UCA XML generation with explicit shell-runtime predicates."""

from __future__ import annotations

import shlex
from collections.abc import Iterable
from itertools import combinations
from xml.etree import ElementTree as ET

from ..model import Action, Command, Kind, LocalizedText, MatchClause, RefArgument, Reference
from ..runtime import (
    REGISTERED_HELPERS,
    HelperDefinitionError,
    compile_helper,
    execution_dependencies,
)
from .base import Artifact, Backend, BackendError
from .capabilities import BackendCapabilities, Compatibility, Feature, required_features
from .diagnostics import Diagnostic, DiagnosticCode

_MAX_COUNT = 2**31 - 1
_FILE_TYPES = ("audio-files", "image-files", "other-files", "text-files", "video-files")
_TYPES = {
    Kind.FILES: _FILE_TYPES,
    Kind.DIRECTORIES: ("directories",),
    Kind.ANY: ("directories", *_FILE_TYPES),
    Kind.SYMLINKS: ("directories", *_FILE_TYPES),
}
_CODES = {
    Reference.SELECTION_PATH: "%f",
    Reference.SELECTION_PATHS: "%F",
    Reference.SELECTION_URI: "%u",
    Reference.SELECTION_URIS: "%U",
    Reference.TARGET_DIRECTORY: "%f",
    Reference.TARGET_PATHS: "%F",
}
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
    Feature.FILENAME_PATTERNS,
    Feature.MIME_WILDCARDS,
    Feature.DIRECT_COMMAND,
    Feature.HELPER_COMMAND,
    Feature.LITERAL_ARGUMENTS,
    Feature.SELECTION_PATH,
    Feature.SELECTION_PATHS,
    Feature.SELECTION_URI,
    Feature.SELECTION_URIS,
    Feature.TARGET_DIRECTORY,
    Feature.TARGET_PATHS,
    Feature.PREFIXED_REFERENCE,
    Feature.LOCALIZED_NAME,
    Feature.DESCRIPTION,
    Feature.LOCALIZED_DESCRIPTION,
    Feature.ICON,
})
_GUARDED = frozenset({
    Feature.SELECTION_ONLY,
    Feature.KIND_SYMLINKS,
    Feature.LOCAL_SCHEME,
    Feature.SINGLE_DEPENDENCY,
    Feature.MULTIPLE_DEPENDENCIES,
})

# Thunar expands deprecated codes first and libxfce4util expands the rest.
# Every literal percent (including those in POSIX parameter expansions) must
# survive both passes. The second pass changes %% to %, and quotes each path.
def _literal(value: str) -> str:
    return value.replace("%", "%%")


def _shell_arg(value: str) -> str:
    return _literal(shlex.quote(value))


# Search PATH for executable *files*, not shell builtins/functions reported
# by command -v. A subshell scopes the temporary variables; empty PATH
# components have their normal meaning (the working directory).
_HAS_EXEC = _literal(
    'fmak_has_exec() ( '
    'case "$1" in /*) [ -f "$1" ] && [ -x "$1" ]; return;; esac; '
    '[ "${PATH+x}" = x ] || return 1; '
    '_path=$PATH; while :; do _dir=${_path%%:*}; '
    '_dir=${_dir:-.}; '
    '[ -f "$_dir/$1" ] && [ -x "$_dir/$1" ] && return 0; '
    'case "$_path" in *:*) _path=${_path#*:};; *) return 1;; esac; '
    'done ); '
)

# g_file_get_path() alone is not a strict URI-scheme predicate. %U also
# tells Thunar that this entry supports multiple selections, even when
# the actual command needs only a singular argument or no reference.
_LOCAL_GUARD = (
    'set -- %U; [ "$#" -gt 0 ] || '
    "{ printf 'fm-action-kit: no effective URIs supplied\\n' >&2; exit 1; }; "
    'for _uri do case "$_uri" in file:*) ;; *) '
    "printf 'fm-action-kit: non-file URI refused\\n' >&2; exit 1;; "
    'esac; done; '
)


def _needs_selection_guard(action: Action) -> bool:
    return any(r.feature is Feature.SELECTION_ONLY for r in required_features(action))


def _command(action: Action) -> str:
    run = action.run
    if not isinstance(run, Command):
        run = compile_helper(action, selection_parent_cwd=_needs_selection_guard(action))
    parts = [_LOCAL_GUARD]
    dependencies = execution_dependencies(action)
    if dependencies:
        parts.append(_HAS_EXEC)
        for executable in dependencies:
            message = _shell_arg(f"fm-action-kit: required executable unavailable: {executable}")
            parts.append(
                f"fmak_has_exec {_shell_arg(executable)} || "
                f"{{ printf '%%s\\n' {message} >&2; exit 127; }}; "
            )
    tokens = ["exec", _shell_arg(run.executable)]
    for arg in run.args:
        if isinstance(arg, RefArgument):
            if arg.ref not in _CODES:
                raise BackendError(f"Unsupported argument reference: {arg.ref}")
            tokens.append((_shell_arg(arg.prefix) if arg.prefix else "") + _CODES[arg.ref])
        else:
            tokens.append(_shell_arg(arg))
    parts.append(" ".join(tokens))
    return "".join(parts)


def _count_range(clause: MatchClause) -> str:
    lo = clause.count.minimum
    hi = clause.count.maximum if clause.count.maximum is not None else _MAX_COUNT
    return f"{lo}-{hi}"


def _clause_types(clause: MatchClause) -> tuple[str, ...]:
    # Source-verified mapping in Thunar 4.20.6's types_from_mime_type.
    if clause.kind is Kind.FILES and clause.mime_types == ("image/*",):
        return ("image-files",)
    return _TYPES[clause.kind]


def _disjoint(a: MatchClause, b: MatchClause) -> bool:
    # Only prove disjointness from types and counts. Do not guess whether
    # arbitrary glob patterns are disjoint.
    if (
        a.kind in _TYPES and b.kind in _TYPES
        and not set(_clause_types(a)).intersection(_clause_types(b))
    ):
        return True
    return (
        (a.count.maximum is not None and a.count.maximum < b.count.minimum)
        or (b.count.maximum is not None and b.count.maximum < a.count.minimum)
    )


def _constraint(location: str, message: str, feature: Feature) -> Diagnostic:
    return Diagnostic(
        DiagnosticCode.BACKEND_CONSTRAINT, location, message, Compatibility.UNSUPPORTED, feature
    )


def _localized(parent: ET.Element, tag: str, localized: LocalizedText) -> None:
    ET.SubElement(parent, tag).text = localized.get()
    for locale, value in sorted(localized.translations):
        if locale != "en":
            ET.SubElement(parent, tag, {"xml:lang": locale}).text = value


class ThunarBackend(Backend):
    """Generate one UCA document, not an installer or merger for live configuration."""

    def __init__(self) -> None:
        super().__init__(
            BackendCapabilities("thunar", native=_NATIVE, runtime_checks=_GUARDED),
            implemented_runtime_checks=_GUARDED,
        )

    def additional_diagnostics(self, action: Action) -> Iterable[Diagnostic]:
        # Only registered helpers with the appropriate flag implement the CWD
        # guard; a generic command never receives an unguarded selection-only
        # capability simply because the adapter supports this helper.
        if isinstance(action.run, Command) and _needs_selection_guard(action):
            yield _constraint(
                "/match", "Selection-only CWD guard requires a registered context-aware helper",
                Feature.SELECTION_ONLY,
            )
        elif not isinstance(action.run, Command):
            try:
                compile_helper(action, selection_parent_cwd=_needs_selection_guard(action))
            except HelperDefinitionError as exc:
                yield _constraint("/run/helper", str(exc), Feature.HELPER_COMMAND)
        spec = None if isinstance(action.run, Command) else REGISTERED_HELPERS.get(action.run.name)
        if any(c.kind is Kind.SYMLINKS for c in action.match) and (
            spec is None or not spec.symlink_kind_guard
        ):
            yield _constraint(
                "/match", "Symlink kind validation requires a registered link-aware helper",
                Feature.KIND_SYMLINKS,
            )
        if isinstance(action.run, Command) and action.run.executable.startswith("-"):
            yield _constraint(
                "/run/argv/0", "A command starting with '-' is ambiguous to POSIX exec",
                Feature.DIRECT_COMMAND,
            )
        for i, clause in enumerate(action.match):
            path = f"/match/{i}"
            if clause.mime_types and not (
                clause.kind is Kind.FILES and clause.mime_types == ("image/*",)
            ):
                yield _constraint(
                    f"{path}/mime_types", "Thunar supports only the image/* wildcard on files",
                    Feature.MIME_WILDCARDS,
                )
            if max(clause.count.minimum, clause.count.maximum or 0) > _MAX_COUNT:
                yield _constraint(
                    f"{path}/count", "Selection count exceeds Thunar's integer range",
                    Feature.COUNT_RANGE,
                )
            if any(
                ";" in p or p != p.strip(" \t\r\n\v\f") or "[" in p or p.startswith("!")
                for p in clause.patterns
            ):
                yield _constraint(
                    f"{path}/patterns",
                    "UCA cannot preserve semicolons, surrounding whitespace, "
                    "negation or bracket glob expressions",
                    Feature.FILENAME_PATTERNS,
                )
        if any(not _disjoint(a, b) for a, b in combinations(action.match, 2)):
            yield _constraint(
                "/match", "Alternatives must have disjoint type or count predicates "
                "to avoid duplicate menu entries",
                Feature.MATCH_ALTERNATIVES,
            )

    def _render(self, actions: tuple[Action, ...]) -> Iterable[Artifact]:
        root = ET.Element("actions")
        for action in actions:
            command = _command(action)
            for i, clause in enumerate(action.match, 1):
                entry = ET.SubElement(root, "action")
                if action.icon is not None:
                    ET.SubElement(entry, "icon").text = action.icon
                _localized(entry, "name", action.name)
                suffix = f"--{i}" if len(action.match) > 1 else ""
                ET.SubElement(entry, "unique-id").text = f"fm-action-kit-{action.id}{suffix}"
                ET.SubElement(entry, "command").text = command
                if action.description is not None:
                    _localized(entry, "description", action.description)
                ET.SubElement(entry, "range").text = _count_range(clause)
                ET.SubElement(entry, "patterns").text = ";".join(clause.patterns) or "*"
                for tag in _clause_types(clause):
                    ET.SubElement(entry, tag)
        ET.indent(root, space="  ")
        content = '<?xml version="1.0" encoding="UTF-8"?>\n' + ET.tostring(
            root, encoding="unicode"
        ) + "\n"
        # Catch XML-incompatible Unicode before attempting to write anything.
        try:
            ET.fromstring(content)
        except (ET.ParseError, UnicodeError) as exc:
            raise BackendError(f"Could not serialize valid UCA XML: {exc}") from exc
        yield Artifact("uca.xml", content)
