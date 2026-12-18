"""Reusable DES-EMA desktop-entry serialization, independent of menu matching."""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from typing import TypeAlias

from ..model import LocalizedText

Value: TypeAlias = str | bool | tuple[str, ...]
Fields: TypeAlias = Mapping[str, Value]

_KEY = re.compile(r"[A-Za-z][A-Za-z0-9-]*(?:\[[a-z]{2,3}(?:_[A-Z]{2})?\])?")
_PROFILE = re.compile(r"[a-zA-Z0-9_-]+")


def escape_value(value: str, *, list_item: bool = False) -> str:
    """Serialize a GKeyFile string; keep command-line quoting a separate layer."""
    if "\x00" in value:
        raise ValueError("Desktop-entry values cannot contain NUL")
    leading = len(value) - len(value.lstrip(" "))
    trailing = len(value.rstrip(" "))
    result = []
    for index, char in enumerate(value):
        if char == " " and (index < leading or index >= trailing):
            result.append(r"\s")
        elif char == ";" and list_item:
            result.append(r"\;")
        else:
            result.append({"\\": r"\\", "\n": r"\n", "\r": r"\r", "\t": r"\t"}.get(char, char))
    return "".join(result)


def serialize_value(value: Value) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, tuple):
        return "".join(escape_value(item, list_item=True) + ";" for item in value)
    return escape_value(value)


def literal_percent(value: str) -> str:
    """Escape a literal percent for DES-EMA field-code expansion."""
    return value.replace("%", "%%")


def localized_fields(
    key: str, value: LocalizedText, *, expand_percent: bool = True
) -> dict[str, Value]:
    """Use English as the unqualified fallback and emit other locale keys."""
    result: dict[str, Value] = {
        key: literal_percent(value.get("en")) if expand_percent else value.get("en")
    }
    for locale, text in sorted(value.translations):
        if locale != "en":
            result[f"{key}[{locale}]"] = literal_percent(text) if expand_percent else text
    return result


def _section(name: str, fields: Fields) -> str:
    lines = [f"[{name}]"]
    for key, value in fields.items():
        if not _KEY.fullmatch(key):
            raise ValueError(f"Invalid desktop-entry key: {key!r}")
        lines.append(f"{key}={serialize_value(value)}")
    return "\n".join(lines)


def serialize_action(entry: Fields, profiles: Sequence[tuple[str, Fields]]) -> str:
    """Serialize a DES-EMA action with ordered, uniquely named profiles."""
    ids = tuple(name for name, _ in profiles)
    if not ids or len(set(ids)) != len(ids) or any(not _PROFILE.fullmatch(i) for i in ids):
        raise ValueError("DES-EMA actions require unique, valid profile IDs")
    if {"Type", "Profiles"} & entry.keys():
        raise ValueError("Type and Profiles are generated automatically")
    if "Name" not in entry or any("Exec" not in fields for _, fields in profiles):
        raise ValueError("DES-EMA actions require a name and executable profiles")
    main: dict[str, Value] = {"Type": "Action", **entry, "Profiles": ids}
    sections = [_section("Desktop Entry", main)]
    sections.extend(_section(f"X-Action-Profile {name}", fields) for name, fields in profiles)
    return "\n\n".join(sections) + "\n"
