"""Backend capability model and generation interface.

Concrete file-manager adapters are added in later stages.
"""

from .base import Artifact, Backend, BackendError, GenerationResult
from .capabilities import (
    BackendCapabilities,
    Compatibility,
    Feature,
    Requirement,
    required_features,
)
from .diagnostics import Assessment, Diagnostic, DiagnosticCode, assess_action

__all__ = [
    "Artifact",
    "Assessment",
    "Backend",
    "BackendCapabilities",
    "BackendError",
    "Compatibility",
    "Diagnostic",
    "DiagnosticCode",
    "Feature",
    "GenerationResult",
    "Requirement",
    "assess_action",
    "required_features",
]
