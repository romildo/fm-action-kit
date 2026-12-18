"""Structured per-action compatibility assessment."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum

from ..model import Action
from .capabilities import (
    BackendCapabilities,
    Compatibility,
    Feature,
    Requirement,
    required_features,
)


class DiagnosticCode(StrEnum):
    BACKEND_FILTERED = "backend-filtered"
    MISSING_CAPABILITY = "missing-capability"
    RUNTIME_CHECK_REQUIRED = "runtime-check-required"
    PRESENTATION_UNAVAILABLE = "presentation-unavailable"
    BACKEND_CONSTRAINT = "backend-constraint"
    RUNTIME_GENERATION_DEFERRED = "runtime-generation-deferred"


@dataclass(frozen=True, slots=True)
class Diagnostic:
    code: DiagnosticCode
    location: str
    message: str
    impact: Compatibility
    feature: Feature | None = None

    @property
    def severity(self) -> str:
        return "error" if self.impact is Compatibility.UNSUPPORTED else "warning"


@dataclass(frozen=True, slots=True)
class Assessment:
    backend_id: str
    action_id: str
    requirements: tuple[Requirement, ...]
    diagnostics: tuple[Diagnostic, ...] = ()

    @property
    def compatibility(self) -> Compatibility:
        impacts = {diagnostic.impact for diagnostic in self.diagnostics}
        if Compatibility.UNSUPPORTED in impacts:
            return Compatibility.UNSUPPORTED
        if Compatibility.RUNTIME_VALIDATION in impacts:
            return Compatibility.RUNTIME_VALIDATION
        return Compatibility.NATIVE


def assess_action(action: Action, capabilities: BackendCapabilities) -> Assessment:
    """Assess the whole action; unsupported alternatives are not discarded."""
    requirements = required_features(action)
    backend_id = capabilities.backend_id
    if not action.backends.allows(backend_id):
        return Assessment(backend_id, action.id, requirements, (
            Diagnostic(
                DiagnosticCode.BACKEND_FILTERED,
                "/backends",
                f"Action {action.id!r} excludes backend {backend_id!r}",
                Compatibility.UNSUPPORTED,
            ),
        ))

    diagnostics = []
    for requirement in requirements:
        feature = requirement.feature
        support = capabilities.support_for(feature)
        if support is Compatibility.NATIVE:
            continue
        if not requirement.essential:
            code = DiagnosticCode.PRESENTATION_UNAVAILABLE
            impact = Compatibility.NATIVE
            message = f"Backend may omit presentation feature {feature.value!r}"
        elif support is Compatibility.RUNTIME_VALIDATION:
            code = DiagnosticCode.RUNTIME_CHECK_REQUIRED
            impact = support
            message = f"Feature {feature.value!r} requires a runtime check"
        else:
            code = DiagnosticCode.MISSING_CAPABILITY
            impact = Compatibility.UNSUPPORTED
            message = f"Backend cannot represent required feature {feature.value!r}"
        diagnostics.append(Diagnostic(code, requirement.location, message, impact, feature))

    return Assessment(backend_id, action.id, requirements, tuple(diagnostics))
