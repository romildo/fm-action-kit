"""In-memory backend contract shared by per-action and aggregate formats."""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Iterable
from dataclasses import dataclass, replace
from pathlib import PurePosixPath
from typing import final

from ..model import Action
from .capabilities import BackendCapabilities, Compatibility, Feature
from .diagnostics import Assessment, Diagnostic, DiagnosticCode, assess_action


class BackendError(ValueError):
    """Invalid or inconsistent output from a backend."""


@dataclass(frozen=True, slots=True)
class Artifact:
    """One generated UTF-8 text file and its canonical output-relative path."""

    path: str
    content: str

    def __post_init__(self) -> None:
        if not isinstance(self.path, str):
            raise BackendError("Artifact path must be text")
        path = PurePosixPath(self.path)
        if (
            path.is_absolute()
            or not path.parts
            or ".." in path.parts
            or path.as_posix() != self.path
            or "\\" in self.path
            or any(ord(char) < 32 or ord(char) == 127 for char in self.path)
        ):
            raise BackendError(f"Invalid relative artifact path: {self.path!r}")
        if not isinstance(self.content, str) or "\x00" in self.content:
            raise BackendError("Artifact content must be text without NUL characters")
        try:
            self.content.encode("utf-8")
            self.path.encode("utf-8")
        except UnicodeEncodeError as exc:
            raise BackendError("Artifact path and content must be valid UTF-8") from exc


@dataclass(frozen=True, slots=True)
class GenerationResult:
    backend_id: str
    assessments: tuple[Assessment, ...]
    artifacts: tuple[Artifact, ...]
    generated_action_ids: tuple[str, ...]

    @property
    def skipped_action_ids(self) -> tuple[str, ...]:
        return tuple(
            item.action_id for item in self.assessments
            if item.action_id not in self.generated_action_ids
        )


class Backend(ABC):
    """Assess validated actions and render native or explicitly guarded actions.

    Concrete implementations must return artifacts, not write them. They may
    refine the common assessment by adding diagnostics for constraints that
    depend on concrete values or combinations of features. They cannot remove
    common diagnostics or override the fail-closed generation policy.
    """

    def __init__(
        self, capabilities: BackendCapabilities, *,
        implemented_runtime_checks: Iterable[Feature] = (),
    ):
        self._capabilities = capabilities
        self._implemented_runtime_checks = frozenset(Feature(f) for f in implemented_runtime_checks)
        if not self._implemented_runtime_checks <= capabilities.runtime_checks:
            raise BackendError("Implemented runtime checks must be declared in capabilities")

    @property
    def capabilities(self) -> BackendCapabilities:
        return self._capabilities

    @property
    def id(self) -> str:
        return self.capabilities.backend_id

    def additional_diagnostics(self, action: Action) -> Iterable[Diagnostic]:
        """Optional backend-specific constraints; only additive diagnostics."""
        return ()

    @final
    def assess(self, action: Action) -> Assessment:
        assessment = assess_action(action, self.capabilities)
        if not action.backends.allows(self.id):
            return assessment
        return replace(
            assessment,
            diagnostics=assessment.diagnostics + tuple(self.additional_diagnostics(action)),
        )

    @final
    def generate(self, actions: Iterable[Action]) -> GenerationResult:
        """Render native actions and actions whose every runtime check is implemented.

        Merely declaring eligibility for runtime validation is insufficient.
        Unsupported actions and actions with unimplemented predicates are skipped.
        """
        ordered = sorted(actions, key=lambda action: action.id)
        if len({action.id for action in ordered}) != len(ordered):
            raise BackendError("Duplicate action IDs in generation input")

        renderable = []
        assessments = []
        for action in ordered:
            assessment = self.assess(action)
            guarded = (
                assessment.compatibility is Compatibility.RUNTIME_VALIDATION
                and all(
                    d.feature in self._implemented_runtime_checks
                    for d in assessment.diagnostics
                    if d.impact is Compatibility.RUNTIME_VALIDATION
                )
            )
            if assessment.compatibility is Compatibility.NATIVE or guarded:
                renderable.append(action)
            elif assessment.compatibility is Compatibility.RUNTIME_VALIDATION:
                assessment = replace(
                    assessment,
                    diagnostics=assessment.diagnostics + (
                        Diagnostic(
                            DiagnosticCode.RUNTIME_GENERATION_DEFERRED,
                            "/",
                            "Runtime validation is not implemented; action was not generated",
                            Compatibility.RUNTIME_VALIDATION,
                        ),
                    ),
                )
            assessments.append(assessment)

        artifacts = tuple(self._render(tuple(renderable))) if renderable else ()
        if renderable and not artifacts:
            raise BackendError("Backend returned no artifacts for compatible actions")
        _check_artifacts(artifacts)
        return GenerationResult(
            self.id, tuple(assessments), tuple(sorted(artifacts, key=lambda item: item.path)),
            tuple(action.id for action in renderable),
        )

    @abstractmethod
    def _render(self, actions: tuple[Action, ...]) -> Iterable[Artifact]:
        """Render all given actions, possibly as one shared file (e.g. Thunar)."""


def _check_artifacts(artifacts: tuple[Artifact, ...]) -> None:
    if any(not isinstance(item, Artifact) for item in artifacts):
        raise BackendError("Backend must return Artifact objects")
    paths = {item.path for item in artifacts}
    if len(paths) != len(artifacts):
        raise BackendError("Backend returned duplicate artifact paths")
    for path in paths:
        if any(parent.as_posix() in paths for parent in PurePosixPath(path).parents):
            raise BackendError(f"Conflicting artifact file and directory: {path!r}")
