"""Validate structural and cross-field constraints before model construction."""

from __future__ import annotations

import json
from dataclasses import dataclass
from functools import lru_cache
from typing import Any

from jsonschema import Draft202012Validator

from .model import Reference
from .resources import resource_directory


@dataclass(frozen=True, slots=True)
class Issue:
    source: str
    location: str
    message: str

    def __str__(self) -> str:
        return f"{self.source}:{self.location}: {self.message}"


def pointer(path: Any) -> str:
    return "/" + "/".join(str(part).replace("~", "~0").replace("/", "~1") for part in path)


@lru_cache(maxsize=1)
def schema_validator() -> Draft202012Validator:
    schema = json.loads(resource_directory("schemas").joinpath("action.schema.json").read_text(
        encoding="utf-8"
    ))
    Draft202012Validator.check_schema(schema)
    return Draft202012Validator(schema)


def validate_document(document: Any, source: str = "<action>") -> tuple[Issue, ...]:
    """Return all structural issues; cross-field checks run on structurally valid data."""
    try:
        # Safe YAML can still contain recursive aliases, sets, dates, and binary data.
        # Encoding explicitly also rejects surrogate escapes constructed by
        # YAML or present in a programmatically supplied document.
        json.dumps(document, allow_nan=False, ensure_ascii=False).encode("utf-8")
    except (ValueError, TypeError, RecursionError) as exc:
        return (Issue(source, "/", f"Not JSON-compatible: {exc}"),)

    errors = sorted(
        schema_validator().iter_errors(document),
        key=lambda err: (pointer(err.absolute_path), err.message),
    )
    if errors:
        # Expose nested oneOf diagnostics for actionable messages.
        result = []
        for error in errors:
            result.append(Issue(source, pointer(error.absolute_path), error.message))
            for child in error.context:
                result.append(Issue(source, pointer(child.absolute_path), child.message))
        return tuple(result)
    return _semantic(document, source)


def _semantic(document: dict[str, Any], source: str) -> tuple[Issue, ...]:
    issues: list[Issue] = []

    def reject(path: str, message: str) -> None:
        issues.append(Issue(source, path, message))

    def walk(value: Any, path: tuple = ()) -> None:
        if isinstance(value, str):
            if any(ord(char) < 32 or ord(char) == 127 for char in value):
                reject(pointer(path), "Control characters are not supported in action definitions")
            if any(char in "\ufffe\uffff" for char in value):
                reject(pointer(path), "Unicode characters forbidden by XML are not supported")
        elif isinstance(value, list):
            for index, item in enumerate(value):
                walk(item, (*path, index))
        elif isinstance(value, dict):
            for key, item in value.items():
                walk(item, (*path, key))

    walk(document)

    # JSON Schema treats integral floats as integers; this format requires YAML integers.
    if type(document["schema_version"]) is not int:
        reject("/schema_version", "Schema version must be a YAML integer")

    clauses = document["match"]
    for index, clause in enumerate(clauses):
        location = f"/match/{index}"
        count = clause["count"]
        if isinstance(count, dict):
            minimum = count.get("min", 1)
            maximum = count.get("max")
            for bound, value in count.items():
                if type(value) is not int:
                    reject(f"{location}/count/{bound}", "Count bound must be a YAML integer")
        else:
            minimum = maximum = count
            if type(count) is not int:
                reject(f"{location}/count", "Count must be a YAML integer")
        if maximum is not None and minimum > maximum:
            reject(f"{location}/count", "Minimum count exceeds maximum count")
        if "background" in clause.get("contexts", ["selection"]):
            # Background is one effective directory, possibly addressed as a symlink.
            if clause["kind"] not in ("directories", "any", "symlinks"):
                reject(f"{location}/kind", "Background requires directories, symlinks or any kind")
            if minimum > 1 or (maximum is not None and maximum < 1):
                reject(f"{location}/count", "Background count must include one directory")

    run = document["run"]
    if "argv" in run:
        args = run["argv"][1:]
        arg_field = "argv"
        offset = 1
    else:
        args = run.get("args", [])
        arg_field = "args"
        offset = 0

    for index, arg in enumerate(args, offset):
        if isinstance(arg, str):
            continue
        location = f"/run/{arg_field}/{index}"
        ref = Reference(arg["ref"])
        # Effective-item references (target.*) also allow background clauses.
        # In particular, target.paths is plural and local even for one item.
        if ref.plural and "prefix" in arg:
            reject(location, "A plural reference expands to separate arguments and cannot use prefix")
        for clause_index, clause in enumerate(clauses):
            contexts = clause.get("contexts", ["selection"])
            schemes = clause.get("schemes", ["file"])
            count = clause["count"]
            exact_one = count == 1 or count == {"min": 1, "max": 1} or count == {"max": 1}
            if ref.selection and "background" in contexts:
                reject(location, f"Selection reference cannot be used in background clause {clause_index}")
            if ref.local and schemes != ["file"]:
                reject(location, f"Local path reference requires only file scheme in clause {clause_index}")
            if ref is Reference.TARGET_DIRECTORY and (
                clause["kind"] != "directories" or not exact_one
            ):
                reject(location, f"Target directory requires exactly one directory in clause {clause_index}")

    backend = document.get("backends", {})
    overlap = sorted(set(backend.get("include", ())) & set(backend.get("exclude", ())))
    if overlap:
        reject("/backends", f"Backends cannot be both included and excluded: {', '.join(overlap)}")

    return tuple(issues)
