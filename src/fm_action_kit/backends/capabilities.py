"""Conservative capability declarations and requirements of normalized actions."""

from __future__ import annotations

import re
from dataclasses import dataclass
from enum import StrEnum

from ..model import Action, Command, Context, Kind, RefArgument, Reference, SelectionCount
from ..runtime import execution_dependencies, helper_transport_refs


class Compatibility(StrEnum):
    NATIVE = "native"
    RUNTIME_VALIDATION = "runtime-validation"
    UNSUPPORTED = "unsupported"


class Feature(StrEnum):
    # Exact predicates over all effective items, not approximations.
    MATCH_ALTERNATIVES = "match-alternatives"
    SELECTION_CONTEXT = "selection-context"
    SELECTION_ONLY = "selection-only"
    BACKGROUND_ONLY = "background-only"
    SELECTION_AND_BACKGROUND = "selection-and-background"
    COUNT_EXACT = "count-exact"
    COUNT_ANY = "count-any"
    COUNT_MINIMUM = "count-minimum"
    COUNT_MAXIMUM = "count-maximum"
    COUNT_RANGE = "count-range"
    KIND_FILES = "kind-files"
    KIND_DIRECTORIES = "kind-directories"
    KIND_SYMLINKS = "kind-symlinks"
    KIND_ANY = "kind-any"
    LOCAL_SCHEME = "local-scheme"
    SCHEME_LIST = "scheme-list"
    MIME_TYPES = "mime-types"
    MIME_WILDCARDS = "mime-wildcards"
    FILENAME_PATTERNS = "filename-patterns"
    SINGLE_DEPENDENCY = "single-dependency"
    MULTIPLE_DEPENDENCIES = "multiple-dependencies"

    # Execution and argument transport must be exact; validation is insufficient.
    DIRECT_COMMAND = "direct-command"
    HELPER_COMMAND = "helper-command"
    LITERAL_ARGUMENTS = "literal-arguments"
    SELECTION_PATH = "selection.path"
    SELECTION_PATHS = "selection.paths"
    SELECTION_URI = "selection.uri"
    SELECTION_URIS = "selection.uris"
    CONTEXT_DIRECTORY = "context.directory"
    TARGET_DIRECTORY = "target.directory"
    TARGET_PATHS = "target.paths"
    PREFIXED_REFERENCE = "prefixed-reference"

    # Presentation is best effort, with explicit diagnostics on loss.
    LOCALIZED_NAME = "localized-name"
    DESCRIPTION = "description"
    LOCALIZED_DESCRIPTION = "localized-description"
    ICON = "icon"


# Only predicates may be deferred to an actual runtime guard. The backend must
# be able to supply the full context needed to evaluate every deferred predicate.
RUNTIME_CHECKABLE = frozenset({
    Feature.MATCH_ALTERNATIVES,
    Feature.SELECTION_ONLY,
    Feature.BACKGROUND_ONLY,
    Feature.COUNT_EXACT,
    Feature.COUNT_ANY,
    Feature.COUNT_MINIMUM,
    Feature.COUNT_MAXIMUM,
    Feature.COUNT_RANGE,
    Feature.KIND_FILES,
    Feature.KIND_DIRECTORIES,
    Feature.KIND_SYMLINKS,
    Feature.KIND_ANY,
    Feature.LOCAL_SCHEME,
    Feature.SCHEME_LIST,
    Feature.MIME_TYPES,
    Feature.MIME_WILDCARDS,
    Feature.FILENAME_PATTERNS,
    Feature.SINGLE_DEPENDENCY,
    Feature.MULTIPLE_DEPENDENCIES,
})


@dataclass(frozen=True, slots=True)
class BackendCapabilities:
    """A backend's explicitly declared native features and possible runtime checks.

    Undeclared features are unsupported. Runtime eligibility does not imply
    a guard has been implemented or that generation is currently permitted.
    """

    backend_id: str
    native: frozenset[Feature] = frozenset()
    runtime_checks: frozenset[Feature] = frozenset()

    def __post_init__(self) -> None:
        if not re.fullmatch(r"[a-z][a-z0-9]*(?:-[a-z0-9]+)*", self.backend_id):
            raise ValueError(f"Invalid backend ID: {self.backend_id!r}")
        native = frozenset(Feature(feature) for feature in self.native)
        runtime = frozenset(Feature(feature) for feature in self.runtime_checks)
        if native & runtime:
            raise ValueError("A feature cannot be both native and a runtime check")
        invalid = runtime - RUNTIME_CHECKABLE
        if invalid:
            names = ", ".join(sorted(feature.value for feature in invalid))
            raise ValueError(f"Runtime validation cannot supply these features: {names}")
        object.__setattr__(self, "native", native)
        object.__setattr__(self, "runtime_checks", runtime)

    def support_for(self, feature: Feature) -> Compatibility:
        if feature in self.native:
            return Compatibility.NATIVE
        if feature in self.runtime_checks:
            return Compatibility.RUNTIME_VALIDATION
        return Compatibility.UNSUPPORTED


@dataclass(frozen=True, slots=True)
class Requirement:
    feature: Feature
    location: str
    essential: bool = True


_KIND_FEATURE = {
    Kind.FILES: Feature.KIND_FILES,
    Kind.DIRECTORIES: Feature.KIND_DIRECTORIES,
    Kind.SYMLINKS: Feature.KIND_SYMLINKS,
    Kind.ANY: Feature.KIND_ANY,
}

_REFERENCE_FEATURE = {
    Reference.SELECTION_PATH: Feature.SELECTION_PATH,
    Reference.SELECTION_PATHS: Feature.SELECTION_PATHS,
    Reference.SELECTION_URI: Feature.SELECTION_URI,
    Reference.SELECTION_URIS: Feature.SELECTION_URIS,
    Reference.CONTEXT_DIRECTORY: Feature.CONTEXT_DIRECTORY,
    Reference.TARGET_DIRECTORY: Feature.TARGET_DIRECTORY,
    Reference.TARGET_PATHS: Feature.TARGET_PATHS,
}


def _count_feature(count: SelectionCount) -> Feature:
    if count.minimum == count.maximum:
        return Feature.COUNT_EXACT
    if count.maximum is None:
        return Feature.COUNT_ANY if count.minimum == 1 else Feature.COUNT_MINIMUM
    return Feature.COUNT_MAXIMUM if count.minimum == 1 else Feature.COUNT_RANGE


def required_features(action: Action) -> tuple[Requirement, ...]:
    """Extract per-field requirements without importing any native backend.

    Input is a validated, normalized Action. Each alternative is significant;
    dropping even one clause changes the intended behavior of the action.
    """
    result: list[Requirement] = []

    def require(feature: Feature, location: str, essential: bool = True) -> None:
        result.append(Requirement(feature, location, essential))

    if len(action.match) > 1:
        require(Feature.MATCH_ALTERNATIVES, "/match")

    for index, clause in enumerate(action.match):
        path = f"/match/{index}"
        contexts = frozenset(clause.contexts)
        if contexts == {Context.SELECTION}:
            # A background is modeled as exactly one directory. If count or
            # kind already excludes it, no separate context discriminator is
            # needed, provided the backend faithfully models background items.
            # A displayed directory can itself be reached through a symlink.
            accepts_background = clause.count.includes(1) and clause.kind in (
                Kind.DIRECTORIES, Kind.ANY, Kind.SYMLINKS
            )
            context_feature = (
                Feature.SELECTION_ONLY if accepts_background else Feature.SELECTION_CONTEXT
            )
        elif contexts == {Context.BACKGROUND}:
            context_feature = Feature.BACKGROUND_ONLY
        else:
            context_feature = Feature.SELECTION_AND_BACKGROUND
        require(context_feature, f"{path}/contexts")
        require(_count_feature(clause.count), f"{path}/count")
        require(_KIND_FEATURE[clause.kind], f"{path}/kind")
        require(
            Feature.LOCAL_SCHEME if clause.schemes == ("file",) else Feature.SCHEME_LIST,
            f"{path}/schemes",
        )
        if clause.mime_types:
            # A mixed exact/wildcard list needs both features.
            if any(not item.endswith("/*") for item in clause.mime_types):
                require(Feature.MIME_TYPES, f"{path}/mime_types")
            if any(item.endswith("/*") for item in clause.mime_types):
                require(Feature.MIME_WILDCARDS, f"{path}/mime_types")
        if clause.patterns:
            require(Feature.FILENAME_PATTERNS, f"{path}/patterns")

    dependencies = execution_dependencies(action)
    if dependencies:
        require(
            Feature.SINGLE_DEPENDENCY if len(dependencies) == 1
            else Feature.MULTIPLE_DEPENDENCIES,
            "/requires/executables",
        )

    run = action.run
    if isinstance(run, Command):
        require(Feature.DIRECT_COMMAND, "/run/argv")
        arg_path, offset = "/run/argv", 1
    else:
        require(Feature.HELPER_COMMAND, "/run/helper")
        for reference in helper_transport_refs(run):
            require(_REFERENCE_FEATURE[reference], "/run/args")
        arg_path, offset = "/run/args", 0

    for index, argument in enumerate(run.args, offset):
        path = f"{arg_path}/{index}"
        if isinstance(argument, RefArgument):
            require(_REFERENCE_FEATURE[argument.ref], f"{path}/ref")
            if argument.prefix:
                require(Feature.PREFIXED_REFERENCE, f"{path}/prefix")
        else:
            require(Feature.LITERAL_ARGUMENTS, path)

    if len(action.name.translations) > 1:
        require(Feature.LOCALIZED_NAME, "/name", essential=False)
    if action.description is not None:
        require(Feature.DESCRIPTION, "/description", essential=False)
        if len(action.description.translations) > 1:
            require(Feature.LOCALIZED_DESCRIPTION, "/description", essential=False)
    if action.icon is not None:
        require(Feature.ICON, "/icon", essential=False)

    return tuple(result)
