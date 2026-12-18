"""Back up an operation, apply it, and provide fail-closed interruption recovery."""

from __future__ import annotations

import re
import secrets
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from .files import (
    DESKTOP_FILE,
    DIGEST,
    ManagementError,
    Snapshot,
    check_writable,
    json_bytes,
    read_json,
    read_snapshot,
    safe_dirs,
    write_change,
)

MANIFEST = "manifest.json"
PENDING = "pending.json"
_BACKUP_ID = re.compile(r"[0-9]{8}T[0-9]{6}-[0-9a-f]{16}")


@dataclass(frozen=True, slots=True)
class Locations:
    backend: str
    target: Path
    state: Path

    @property
    def manifest(self) -> Path:
        return self.state / MANIFEST

    @property
    def pending(self) -> Path:
        return self.state / PENDING

    def path_for(self, key: str) -> Path:
        if key == MANIFEST:
            return self.manifest
        if self.backend == "pcmanfm-qt" and DESKTOP_FILE.fullmatch(key):
            return self.target / key
        if self.backend == "thunar" and key == "uca.xml":
            return self.target / key
        raise ManagementError(f"Unsafe backup target: {key!r}")


@dataclass(frozen=True, slots=True)
class Change:
    key: str
    before: Snapshot | None
    after: Snapshot | None


def require_no_pending(loc: Locations) -> None:
    if read_snapshot(loc.pending) is not None:
        raise ManagementError(
            f"Interrupted transaction at {loc.pending}; run recover --backend {loc.backend}"
        )


def fingerprint(value: Snapshot | None):
    return value.fingerprint if value is not None else None


def _validate_fingerprint(value) -> None:
    if value is not None and (
        not isinstance(value, dict) or set(value) != {"sha256", "mode"}
        or not isinstance(value["sha256"], str) or not DIGEST.fullmatch(value["sha256"])
        or type(value["mode"]) is not int or not 0 <= value["mode"] <= 0o777
    ):
        raise ManagementError("Invalid transaction fingerprint")


def _record(loc: Locations, changes: tuple[Change, ...]) -> tuple[Path, Snapshot]:
    timestamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%S")
    backup = loc.state / "backups" / f"{timestamp}-{secrets.token_hex(8)}"
    safe_dirs(backup.parent, create=True)
    backup.mkdir(mode=0o700)
    records = []
    for i, change in enumerate(changes):
        if change.before is not None:
            write_change(backup / f"{i}.before", None, Snapshot(change.before.data, 0o600))
        records.append({
            "key": change.key, "before": fingerprint(change.before),
            "after": fingerprint(change.after),
        })
    plan = {
        "version": 1, "backend": loc.backend, "target": str(loc.target),
        "changes": records,
    }
    write_change(backup / "plan.json", None, Snapshot(json_bytes(plan), 0o600))
    marker = Snapshot(json_bytes({"backup": backup.name}), 0o600)
    write_change(loc.pending, None, marker)
    return backup, marker


def _load_recovery(loc: Locations):
    marker = read_snapshot(loc.pending)
    if marker is None:
        return None
    raw = read_json(marker, "pending transaction")
    if not isinstance(raw, dict) or set(raw) != {"backup"} or (
        not isinstance(raw["backup"], str) or not _BACKUP_ID.fullmatch(raw["backup"])
    ):
        raise ManagementError("Invalid pending transaction")
    backup = loc.state / "backups" / raw["backup"]
    plan = read_snapshot(backup / "plan.json")
    if plan is None:
        raise ManagementError(f"Missing transaction plan: {backup}")
    data = read_json(plan, "transaction plan")
    if (
        not isinstance(data, dict) or set(data) != {"version", "backend", "target", "changes"}
        or type(data["version"]) is not int or data["version"] != 1
        or data["backend"] != loc.backend
        or data["target"] != str(loc.target) or not isinstance(data["changes"], list)
    ):
        raise ManagementError("Transaction plan does not match current installation locations")
    reversals = []
    seen = set()
    for i, record in enumerate(data["changes"]):
        if not isinstance(record, dict) or set(record) != {"key", "before", "after"}:
            raise ManagementError("Invalid backup record")
        key = record["key"]
        if not isinstance(key, str) or key in seen:
            raise ManagementError("Invalid or duplicate backup target")
        seen.add(key)
        path = loc.path_for(key)
        before, after = record["before"], record["after"]
        _validate_fingerprint(before)
        _validate_fingerprint(after)
        snapshot = None
        if before is not None:
            saved = read_snapshot(backup / f"{i}.before")
            if saved is None:
                raise ManagementError(f"Missing backup data: {backup}/{i}.before")
            snapshot = Snapshot(saved.data, before["mode"])
            if fingerprint(snapshot) != before:
                raise ManagementError(f"Backup checksum mismatch: {backup}/{i}.before")
        current = read_snapshot(path)
        if fingerprint(current) == before:
            continue
        if fingerprint(current) != after:
            raise ManagementError(f"Cannot recover: configuration changed independently: {path}")
        check_writable(path, current)
        reversals.append(Change(key, current, snapshot))
    # Clearing the marker is itself a required write. Check it before
    # restoring anything, including when a recovery preview is requested.
    check_writable(loc.pending, marker)
    return backup, marker, tuple(reversed(reversals))


def recover(loc: Locations, *, dry_run: bool = False) -> tuple[Path | None, tuple[str, ...]]:
    loaded = _load_recovery(loc)
    if loaded is None:
        return None, ()
    backup, marker, reversals = loaded
    if not dry_run:
        for change in reversals:
            write_change(loc.path_for(change.key), change.before, change.after)
        write_change(loc.pending, marker, None)
    return backup, tuple(str(loc.path_for(c.key)) for c in reversals)


def apply(loc: Locations, changes: tuple[Change, ...]) -> Path | None:
    if not changes:
        return None
    require_no_pending(loc)
    for change in changes:
        path = loc.path_for(change.key)
        if read_snapshot(path) != change.before:
            raise ManagementError(f"Configuration changed since planning: {path}")
        check_writable(path, change.before)
    backup, marker = _record(loc, changes)
    try:
        for change in changes:
            write_change(loc.path_for(change.key), change.before, change.after)
        write_change(loc.pending, marker, None)
    except (OSError, ManagementError, KeyboardInterrupt) as exc:
        try:
            recovered, _ = recover(loc)
            if recovered is None:
                raise ManagementError(
                    "Pending marker already removed; inspect status before retrying"
                )
        except (OSError, ManagementError, KeyboardInterrupt) as rollback:
            raise ManagementError(
                f"Operation interrupted: {exc}; recovery requires attention: {rollback}. "
                f"Backup retained at {backup}"
            ) from exc
        raise ManagementError(f"Operation rolled back: {exc}. Backup: {backup}") from exc
    return backup
