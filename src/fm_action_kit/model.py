"""Immutable normalized model. Native field codes belong to future backends."""

from __future__ import annotations

from dataclasses import dataclass
from enum import StrEnum
from typing import TypeAlias


class Kind(StrEnum):
    FILES = "files"
    DIRECTORIES = "directories"
    SYMLINKS = "symlinks"
    ANY = "any"


class Context(StrEnum):
    SELECTION = "selection"
    BACKGROUND = "background"


class Reference(StrEnum):
    SELECTION_PATH = "selection.path"
    SELECTION_PATHS = "selection.paths"
    SELECTION_URI = "selection.uri"
    SELECTION_URIS = "selection.uris"
    CONTEXT_DIRECTORY = "context.directory"
    TARGET_DIRECTORY = "target.directory"
    TARGET_PATHS = "target.paths"

    @property
    def plural(self) -> bool:
        return self in (self.SELECTION_PATHS, self.SELECTION_URIS, self.TARGET_PATHS)

    @property
    def local(self) -> bool:
        return self not in (self.SELECTION_URI, self.SELECTION_URIS)

    @property
    def selection(self) -> bool:
        return self.value.startswith("selection.")


@dataclass(frozen=True, slots=True)
class LocalizedText:
    translations: tuple[tuple[str, str], ...]

    def get(self, locale: str = "en") -> str:
        """Prefer full locale, then language, then required English default."""
        values = dict(self.translations)
        key = locale.split(".", 1)[0].split("@", 1)[0].replace("-", "_")
        language, _, region = key.partition("_")
        key = language.lower() + ("_" + region.upper() if region else "")
        return values.get(key, values.get(language.lower(), values["en"]))


@dataclass(frozen=True, slots=True)
class SelectionCount:
    minimum: int
    maximum: int | None

    def includes(self, count: int) -> bool:
        return count >= self.minimum and (self.maximum is None or count <= self.maximum)

    @property
    def exact_one(self) -> bool:
        return self.minimum == self.maximum == 1


@dataclass(frozen=True, slots=True)
class MatchClause:
    count: SelectionCount
    kind: Kind
    schemes: tuple[str, ...]
    contexts: tuple[Context, ...]
    mime_types: tuple[str, ...] = ()
    patterns: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class RefArgument:
    ref: Reference
    prefix: str = ""


Argument: TypeAlias = str | RefArgument


@dataclass(frozen=True, slots=True)
class Command:
    executable: str
    args: tuple[Argument, ...]


@dataclass(frozen=True, slots=True)
class Helper:
    name: str
    args: tuple[Argument, ...]


@dataclass(frozen=True, slots=True)
class BackendFilter:
    include: tuple[str, ...] = ()
    exclude: tuple[str, ...] = ()

    def allows(self, backend: str) -> bool:
        return (not self.include or backend in self.include) and backend not in self.exclude


@dataclass(frozen=True, slots=True)
class Action:
    schema_version: int
    id: str
    name: LocalizedText
    description: LocalizedText | None
    icon: str | None
    executables: tuple[str, ...]
    match: tuple[MatchClause, ...]
    run: Command | Helper
    backends: BackendFilter
