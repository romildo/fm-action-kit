"""Load a catalog without executing its commands."""

from __future__ import annotations

from dataclasses import dataclass
from importlib.resources.abc import Traversable
from pathlib import Path
from typing import Any

import yaml

from .model import (
    Action,
    Argument,
    BackendFilter,
    Command,
    Context,
    Helper,
    Kind,
    LocalizedText,
    MatchClause,
    RefArgument,
    Reference,
    SelectionCount,
)
from .resources import resource_directory
from .validator import Issue, validate_document


class CatalogError(ValueError):
    def __init__(self, issues: tuple[Issue, ...]):
        self.issues = issues
        super().__init__("\n".join(map(str, issues)))


class StrictSafeLoader(yaml.SafeLoader):
    """Require string mapping keys; reject duplicates and YAML merge keys."""

    def construct_mapping(self, node, deep=False):
        if not isinstance(node, yaml.MappingNode):
            return super().construct_mapping(node, deep=deep)
        result = {}
        for key_node, value_node in node.value:
            if key_node.tag != "tag:yaml.org,2002:str":
                raise yaml.constructor.ConstructorError(
                    None, None, "Mapping keys must be strings (merge keys unsupported)",
                    key_node.start_mark,
                )
            key = self.construct_object(key_node, deep=deep)
            if key in result:
                raise yaml.constructor.ConstructorError(
                    None, None, f"Duplicate mapping key: {key!r}", key_node.start_mark
                )
            result[key] = self.construct_object(value_node, deep=deep)
        return result


@dataclass(frozen=True, slots=True)
class Catalog:
    actions: tuple[Action, ...]

    def get(self, action_id: str) -> Action:
        for action in self.actions:
            if action.id == action_id:
                return action
        raise KeyError(action_id)


def _localized(raw: dict[str, str]) -> LocalizedText:
    return LocalizedText(tuple(sorted(raw.items())))


def _arguments(raw: list) -> tuple[Argument, ...]:
    return tuple(
        value if isinstance(value, str) else RefArgument(
            Reference(value["ref"]), value.get("prefix", "")
        )
        for value in raw
    )


def _count(raw: int | dict[str, int]) -> SelectionCount:
    if isinstance(raw, int):
        return SelectionCount(raw, raw)
    return SelectionCount(raw.get("min", 1), raw.get("max"))


def _normalize(raw: dict[str, Any]) -> Action:
    matches = tuple(
        MatchClause(
            count=_count(clause["count"]),
            kind=Kind(clause["kind"]),
            schemes=tuple(clause.get("schemes", ["file"])),
            contexts=tuple(Context(context) for context in clause.get("contexts", ["selection"])),
            mime_types=tuple(clause.get("mime_types", [])),
            patterns=tuple(clause.get("patterns", [])),
        )
        for clause in raw["match"]
    )
    spec = raw["run"]
    run: Command | Helper
    if "argv" in spec:
        run = Command(spec["argv"][0], _arguments(spec["argv"][1:]))
    else:
        run = Helper(spec["helper"], _arguments(spec.get("args", [])))
    backend = raw.get("backends", {})
    dependencies = list(raw.get("requires", {}).get("executables", []))
    if isinstance(run, Command) and run.executable not in dependencies:
        dependencies.insert(0, run.executable)
    return Action(
        schema_version=raw["schema_version"],
        id=raw["id"],
        name=_localized(raw["name"]),
        description=_localized(raw["description"]) if "description" in raw else None,
        icon=raw.get("icon"),
        executables=tuple(dependencies),
        match=matches,
        run=run,
        backends=BackendFilter(tuple(backend.get("include", [])), tuple(backend.get("exclude", []))),
    )


def load_action(text: str, source: str = "<action>") -> Action:
    """Parse one action definition and report diagnostics with source and field paths."""
    try:
        # A customized SafeLoader, not the unsafe default YAML loader.
        raw = yaml.load(text, Loader=StrictSafeLoader)
    except (yaml.YAMLError, ValueError, OverflowError, RecursionError) as exc:
        # SafeLoader scalar constructors may raise plain ValueError (e.g.
        # invalid dates or Python's integer digit limit) rather than YAMLError.
        raise CatalogError((Issue(source, "/", str(exc)),)) from exc
    issues = validate_document(raw, source)
    if issues:
        raise CatalogError(issues)
    return _normalize(raw)


def _action_files(root: Traversable):
    for item in sorted(root.iterdir(), key=lambda entry: entry.name):
        # Do not traverse external trees or symlink cycles.
        if isinstance(item, Path) and item.is_symlink():
            continue
        if item.is_dir():
            yield from _action_files(item)
        elif item.is_file() and item.name.endswith((".yaml", ".yml")):
            yield item


def load_catalog(directory: Path | None = None) -> Catalog:
    """Load a complete catalog, aggregating parse, validation and duplicate-ID errors."""
    root = directory if directory is not None else resource_directory("actions")
    if not root.is_dir():
        raise CatalogError((Issue(str(root), "/", "Catalog directory does not exist"),))
    issues: list[Issue] = []
    actions: dict[str, Action] = {}
    sources: dict[str, str] = {}
    try:
        for item in _action_files(root):
            source = str(item)
            try:
                action = load_action(item.read_text(encoding="utf-8"), source)
            except CatalogError as exc:
                issues.extend(exc.issues)
                continue
            except (OSError, UnicodeError) as exc:
                issues.append(Issue(source, "/", str(exc)))
                continue
            if action.id in actions:
                issues.append(Issue(source, "/id", f"Duplicate action ID {action.id!r}; "
                                    f"already defined in {sources[action.id]}"))
            else:
                actions[action.id] = action
                sources[action.id] = source
    except (OSError, RecursionError) as exc:
        issues.append(Issue(str(root), "/", str(exc)))
    if not actions and not issues:
        issues.append(Issue(str(root), "/", "No YAML action definitions found"))
    if issues:
        raise CatalogError(tuple(issues))
    return Catalog(tuple(actions[key] for key in sorted(actions)))
