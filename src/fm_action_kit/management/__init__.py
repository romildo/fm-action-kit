"""Per-user action ownership, selective installation and removal."""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from pathlib import Path
from xml.dom import Node

from ..backends import GenerationResult
from .files import (
    ACTION_ID,
    DIGEST,
    MAX_FILE,
    ManagementError,
    Snapshot,
    check_writable,
    json_bytes,
    read_json,
    read_snapshot,
    resolve_directory,
    sha,
)
from .transaction import MANIFEST, Change, Locations, require_no_pending
from .uca import entry_hash, indexed, merge, parse_document, serialize_document


def _xdg(variable: str, default: str) -> Path:
    path = Path(os.environ.get(variable, ""))
    return path if path.is_absolute() else Path.home() / default


def locations(backend: str) -> Locations:
    if backend == "pcmanfm-qt":
        target = _xdg("XDG_DATA_HOME", ".local/share") / "file-manager/actions"
    elif backend == "thunar":
        target = _xdg("XDG_CONFIG_HOME", ".config") / "Thunar"
    else:
        raise ManagementError(f"Unknown management backend: {backend}")
    # Resolve directory relocations once, then use the canonical target in
    # both the ownership/recovery records and every filesystem operation.
    # The kit-owned state subtree itself must still be free of symlinks.
    state = resolve_directory(_xdg("XDG_STATE_HOME", ".local/state")) / "fm-action-kit" / backend
    return Locations(backend, resolve_directory(target), state)


def _desktop(action_id: str) -> str:
    return f"fm-action-kit-{action_id}.desktop"


def _uca_id(key: str, action_id: str) -> bool:
    return bool(re.fullmatch(rf"fm-action-kit-{re.escape(action_id)}(?:--[1-9][0-9]*)?", key))


def _valid_keys(backend: str, action_id: str, keys: set[str]) -> bool:
    if backend == "pcmanfm-qt":
        return keys == {_desktop(action_id)}
    if len(keys) == 1:
        return keys == {f"fm-action-kit-{action_id}"}
    return keys == {f"fm-action-kit-{action_id}--{i}" for i in range(1, len(keys) + 1)}


@dataclass(frozen=True, slots=True)
class Ownership:
    snapshot: Snapshot | None
    actions: dict[str, dict[str, str]]


def load_ownership(loc: Locations) -> Ownership:
    require_no_pending(loc)
    snapshot = read_snapshot(loc.manifest)
    if snapshot is None:
        return Ownership(None, {})
    data = read_json(snapshot, "ownership manifest")
    if (
        not isinstance(data, dict) or set(data) != {"version", "backend", "target", "actions"}
        or type(data["version"]) is not int or data["version"] != 1
        or data["backend"] != loc.backend or data["target"] != str(loc.target)
        or not isinstance(data["actions"], dict)
    ):
        raise ManagementError("Ownership manifest does not match current backend/location or version")
    for action_id, entries in data["actions"].items():
        if (
            not ACTION_ID.fullmatch(action_id) or not isinstance(entries, dict) or not entries
            or not _valid_keys(loc.backend, action_id, set(entries))
            or any(not isinstance(value, str) or not DIGEST.fullmatch(value)
                   for value in entries.values())
        ):
            raise ManagementError(f"Invalid ownership record: {action_id}")
    return Ownership(snapshot, data["actions"])


def _rendered(result: GenerationResult) -> dict[str, dict]:
    """Associate native artifacts/entries with their logical action ID."""
    desired: dict[str, dict] = {action_id: {} for action_id in result.generated_action_ids}
    if result.backend_id == "pcmanfm-qt":
        paths = {artifact.path: artifact.content.encode("utf-8") for artifact in result.artifacts}
        for action_id, entries in desired.items():
            key = _desktop(action_id)
            if key not in paths:
                raise ManagementError(f"Backend omitted expected artifact: {key}")
            entries[key] = paths.pop(key)
        if paths:
            raise ManagementError("Unexpected generated desktop artifacts")
    elif desired:
        if len(result.artifacts) != 1 or result.artifacts[0].path != "uca.xml":
            raise ManagementError("Expected one generated UCA document")
        doc = parse_document(result.artifacts[0].content.encode("utf-8"))
        entries = indexed(doc)
        for key, node in entries.items():
            owners = [action_id for action_id in desired if _uca_id(key, action_id)]
            if len(owners) != 1:
                raise ManagementError(f"Unexpected generated UCA entry: {key}")
            desired[owners[0]][key] = node
        if len(entries) != sum(
            node.nodeType == Node.ELEMENT_NODE and node.tagName == "action"
            for node in doc.documentElement.childNodes
        ):
            raise ManagementError("Generated UCA entries lack unique IDs")
    if any(not _valid_keys(result.backend_id, i, set(entries)) for i, entries in desired.items()):
        raise ManagementError("Generated IDs do not match expected action identity")
    return desired


@dataclass(frozen=True, slots=True)
class Plan:
    changes: tuple[Change, ...]
    messages: tuple[str, ...]

    def preflight(self, loc: Locations) -> None:
        for change in self.changes:
            path = loc.path_for(change.key)
            if change.after is not None and len(change.after.data) > MAX_FILE:
                raise ManagementError(f"Result exceeds 16 MiB: {path}")
            if read_snapshot(path) != change.before:
                raise ManagementError(f"Configuration changed since planning: {path}")
            check_writable(path, change.before)


def _verify(key: str, tracked: dict, digest: str | None, *, force: bool) -> bool:
    """Return whether an explicitly authorized, tracked entry has drifted."""
    if digest is None:
        return False
    if key not in tracked:
        raise ManagementError(f"Unmanaged action already exists: {key}; not adopting it")
    if tracked[key] != digest:
        if not force:
            raise ManagementError(
                f"Managed action was locally modified: {key}; not overwriting it. "
                "Use update/uninstall with an explicit selection and --force, "
                "or unmanage to keep local changes."
            )
        return True
    return False


def _desktop_plan(loc, ownership, desired, remove, *, force):
    changes = []
    records = {}
    messages = []
    for action_id in sorted(set(desired) | remove):
        old = ownership.actions.get(action_id, {})
        key = _desktop(action_id)
        before = read_snapshot(loc.target / key)
        modified = _verify(key, old, sha(before.data) if before else None, force=force)
        if modified:
            messages.append(f"Force: locally modified managed entry {key}")
        if action_id in remove:
            after = None
            records[action_id] = {}
        else:
            data = desired[action_id][key]
            after = Snapshot(data, before.mode if before else 0o644)
            records[action_id] = {key: sha(data)}
        if before != after:
            changes.append(Change(key, before, after))
        messages.append(_message(action_id, old, action_id in remove,
                                 before != after or old != records[action_id]))
    return changes, records, messages


def _message(action_id, old, removing, changed):
    if removing:
        verb = "Remove"
    elif not old:
        verb = "Install"
    elif changed:
        verb = "Update/repair"
    else:
        verb = "Unchanged"
    return f"{verb}: {action_id}"


def _uca_plan(loc, ownership, desired, remove, *, force):
    before = read_snapshot(loc.target / "uca.xml")
    doc = parse_document(before.data if before else b"<actions/>")
    existing = indexed(doc)
    old_all, new_all, records = {}, {}, {}
    messages = []
    changed = False
    for action_id in sorted(set(desired) | remove):
        old = ownership.actions.get(action_id, {})
        new = desired.get(action_id, {})
        hashes = {key: entry_hash(node) for key, node in new.items()}
        actual = {}
        for key in sorted(set(old) | set(new)):
            digest = entry_hash(existing[key]) if key in existing else None
            if _verify(key, old, digest, force=force):
                messages.append(f"Force: locally modified managed entry {key}")
            if digest is not None:
                actual[key] = digest
        entry_changed = actual != hashes
        changed |= entry_changed
        records[action_id] = hashes
        old_all.update(old)
        new_all.update(new)
        messages.append(_message(action_id, old, action_id in remove,
                                 entry_changed or old != hashes))
    if not changed:
        return [], records, messages
    merge(doc, existing, old_all, new_all)
    after = Snapshot(serialize_document(doc), before.mode if before else 0o600)
    return [Change("uca.xml", before, after)], records, messages


def _manifest_change(loc: Locations, ownership: Ownership, updated: dict) -> list[Change]:
    if updated == ownership.actions:
        return []
    manifest = Snapshot(json_bytes({
        "version": 1, "backend": loc.backend, "target": str(loc.target), "actions": updated,
    }), 0o600)
    return [Change(MANIFEST, ownership.snapshot, manifest)]


def _require_managed(ownership: Ownership, ids: set[str]) -> None:
    if not ids <= ownership.actions.keys():
        raise ManagementError(f"Not managed: {', '.join(sorted(ids - ownership.actions.keys()))}")


def plan_unmanage(loc: Locations, ownership: Ownership, ids: tuple[str, ...]) -> Plan:
    """Relinquish ownership only, without reading or altering native entries."""
    selected = set(ids)
    _require_managed(ownership, selected)
    updated = {key: value for key, value in ownership.actions.items() if key not in selected}
    result = Plan(tuple(_manifest_change(loc, ownership, updated)),
                  tuple(f"Unmanage: {key} (keep configuration unchanged)" for key in sorted(selected)))
    result.preflight(loc)
    return result


def plan(loc: Locations, ownership: Ownership, *, result: GenerationResult | None = None,
         remove: tuple[str, ...] = (), force: bool = False) -> Plan:
    if result is not None and result.backend_id != loc.backend:
        raise ManagementError("Generation backend does not match installation")
    desired = _rendered(result) if result is not None else {}
    removal = set(remove)
    _require_managed(ownership, removal)
    if force:
        _require_managed(ownership, set(desired))
    if removal & desired.keys():
        raise ManagementError("Cannot install and remove the same action")
    if not desired and not removal:
        return Plan((), ())
    planner = _desktop_plan if loc.backend == "pcmanfm-qt" else _uca_plan
    changes, records, messages = planner(loc, ownership, desired, removal, force=force)
    updated = dict(ownership.actions)
    for action_id, record in records.items():
        if record:
            updated[action_id] = record
        else:
            updated.pop(action_id)
    changes.extend(_manifest_change(loc, ownership, updated))
    result_plan = Plan(tuple(changes), tuple(messages))
    result_plan.preflight(loc)
    return result_plan


def status(loc: Locations, ownership: Ownership) -> tuple[tuple[str, str], ...]:
    rows = []
    if not ownership.actions:
        return ()
    entries = {}
    if loc.backend == "thunar":
        xml = read_snapshot(loc.target / "uca.xml")
        if xml is not None:
            entries = {key: entry_hash(node) for key, node in indexed(parse_document(xml.data)).items()}
    for action_id, record in sorted(ownership.actions.items()):
        actual = {}
        for key in record:
            if loc.backend == "pcmanfm-qt":
                snapshot = read_snapshot(loc.target / key)
                if snapshot is not None:
                    actual[key] = sha(snapshot.data)
            elif key in entries:
                actual[key] = entries[key]
        if any(record[key] != value for key, value in actual.items()):
            state = "modified"
        elif not actual:
            state = "missing"
        elif len(actual) < len(record):
            state = "partial"
        else:
            state = "installed"
        rows.append((action_id, state))
    return tuple(rows)
