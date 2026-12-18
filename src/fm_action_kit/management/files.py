"""Conservative file operations for user-configuration transactions."""

from __future__ import annotations

import ctypes
import fcntl
import hashlib
import json
import os
import re
import stat
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path

MAX_FILE = 16 * 1024 * 1024
ACTION_ID = re.compile(r"[a-z][a-z0-9]*(?:-[a-z0-9]+)*")
DESKTOP_FILE = re.compile(r"fm-action-kit-[a-z][a-z0-9]*(?:-[a-z0-9]+)*\.desktop")
DIGEST = re.compile(r"[0-9a-f]{64}")


class ManagementError(ValueError):
    """A configuration management operation cannot proceed safely."""


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


@dataclass(frozen=True, slots=True)
class Snapshot:
    data: bytes
    mode: int

    @property
    def fingerprint(self) -> dict:
        return {"sha256": sha(self.data), "mode": self.mode}


def resolve_directory(path: Path) -> Path:
    """Resolve deliberate directory aliases without following configuration files.

    Existing symlinks must resolve to real directories. Missing ordinary
    components may be created later, but a dangling link is never treated
    as a directory to be created.
    """
    if not path.is_absolute() or ".." in path.parts:
        raise ManagementError(f"Expected absolute, non-traversing directory: {path}")
    resolved = Path("/")
    for component in path.parts[1:]:
        candidate = resolved / component
        try:
            info = candidate.lstat()
        except FileNotFoundError:
            resolved = candidate
            continue
        if stat.S_ISLNK(info.st_mode):
            try:
                destination = candidate.resolve(strict=True)
                if not stat.S_ISDIR(destination.stat().st_mode):
                    raise ManagementError(f"Directory symlink targets a non-directory: {candidate}")
            except (OSError, RuntimeError) as exc:
                raise ManagementError(f"Cannot resolve directory symlink {candidate}: {exc}") from exc
            resolved = destination
        elif stat.S_ISDIR(info.st_mode):
            resolved = candidate
        else:
            raise ManagementError(f"Refusing non-directory component: {candidate}")
    if resolved.is_relative_to(Path("/nix/store")):
        raise ManagementError(f"Refusing Nix store configuration directory: {resolved}")
    safe_dirs(resolved)
    return resolved


def safe_dirs(path: Path, *, create: bool = False) -> None:
    """Check canonical paths and refuse newly introduced symlinks."""
    if not path.is_absolute() or ".." in path.parts:
        raise ManagementError(f"Expected absolute, non-traversing directory: {path}")
    for part in (*reversed(path.parents), path):
        try:
            info = part.lstat()
        except FileNotFoundError:
            if not create:
                return
            try:
                part.mkdir(mode=0o700)
            except FileExistsError:
                pass
            info = part.lstat()
        if not stat.S_ISDIR(info.st_mode):
            raise ManagementError(f"Refusing symlink or non-directory component: {part}")


def read_snapshot(path: Path) -> Snapshot | None:
    safe_dirs(path.parent)
    try:
        info = path.lstat()
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid() or info.st_nlink != 1:
            raise ManagementError(f"Refusing non-user-owned, linked or non-regular file: {path}")
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except FileNotFoundError:
        return None
    except OSError as exc:
        raise ManagementError(f"Cannot read regular configuration file {path}: {exc}") from exc
    with os.fdopen(fd, "rb") as stream:
        info = os.fstat(stream.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid() or info.st_nlink != 1:
            raise ManagementError(f"Refusing non-user-owned, linked or non-regular file: {path}")
        if info.st_mode & 0o7000:
            raise ManagementError(f"Refusing special permission bits: {path}")
        data = stream.read(MAX_FILE + 1)
        if len(data) > MAX_FILE:
            raise ManagementError(f"Configuration file exceeds 16 MiB: {path}")
        after = os.fstat(stream.fileno())
        if (info.st_size, info.st_mtime_ns, info.st_ctime_ns) != (
            after.st_size, after.st_mtime_ns, after.st_ctime_ns
        ) or len(data) != after.st_size:
            raise ManagementError(f"Configuration changed while reading: {path}")
        return Snapshot(data, stat.S_IMODE(info.st_mode))


def check_writable(path: Path, before: Snapshot | None) -> None:
    safe_dirs(path.parent)
    if before is not None and (
        not before.mode & 0o200 or not os.access(path, os.W_OK)
    ):
        raise ManagementError(f"Read-only configuration file: {path}")
    parent = path.parent
    while not parent.exists():
        parent = parent.parent
    info = parent.stat()
    if not info.st_mode & 0o200 or not os.access(parent, os.W_OK | os.X_OK):
        raise ManagementError(f"Read-only configuration directory: {parent}")


def _sync_dir(path: Path) -> None:
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def write_change(path: Path, before: Snapshot | None, after: Snapshot | None) -> None:
    """Compare the expected snapshot, then publish atomically or remove."""
    if read_snapshot(path) != before:
        raise ManagementError(f"Configuration changed since planning: {path}")
    check_writable(path, before)
    if after is None:
        if before is not None:
            path.unlink()
            _sync_dir(path.parent)
        return
    if len(after.data) > MAX_FILE:
        raise ManagementError(f"Result exceeds 16 MiB: {path}")
    safe_dirs(path.parent, create=True)
    fd, name = tempfile.mkstemp(prefix=".fm-action-kit-", dir=path.parent)
    temp = Path(name)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(after.data)
            stream.flush()
            os.fchmod(stream.fileno(), after.mode)
            os.fsync(stream.fileno())
        if read_snapshot(path) != before:
            raise ManagementError(f"Configuration changed since planning: {path}")
        if before is None:
            # Atomic non-replacing publication for previously absent paths.
            libc = ctypes.CDLL(None, use_errno=True)
            try:
                rename = libc.renameat2
            except AttributeError as exc:
                raise ManagementError("Atomic non-replacing rename is unavailable") from exc
            rename.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int,
                               ctypes.c_char_p, ctypes.c_uint]
            rename.restype = ctypes.c_int
            if rename(-100, os.fsencode(temp), -100, os.fsencode(path), 1):
                code = ctypes.get_errno()
                raise OSError(code, os.strerror(code), path)
        else:
            os.replace(temp, path)
        temp.unlink(missing_ok=True)
        _sync_dir(path.parent)
    finally:
        temp.unlink(missing_ok=True)


def json_bytes(value: object) -> bytes:
    return (json.dumps(value, indent=2, sort_keys=True, ensure_ascii=False) + "\n").encode()


def read_json(snapshot: Snapshot, label: str) -> object:
    def unique(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ManagementError(f"Duplicate JSON key in {label}: {key}")
            result[key] = value
        return result

    try:
        return json.loads(snapshot.data.decode("utf-8"), object_pairs_hook=unique)
    except (UnicodeError, ValueError) as exc:
        raise ManagementError(f"Invalid {label}: {exc}") from exc


def check_state(state: Path) -> None:
    safe_dirs(state)
    try:
        info = state.stat()
    except FileNotFoundError:
        return
    if info.st_uid != os.geteuid() or stat.S_IMODE(info.st_mode) & 0o077:
        raise ManagementError(f"Management state must be private and user-owned: {state}")


@contextmanager
def locked(state: Path) -> Iterator[None]:
    check_state(state)
    safe_dirs(state, create=True)
    check_state(state)
    fd = os.open(state / "lock", os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW | os.O_NONBLOCK, 0o600)
    try:
        info = os.fstat(fd)
        if (
            not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid()
            or info.st_nlink != 1 or stat.S_IMODE(info.st_mode) != 0o600
        ):
            raise ManagementError("Unsafe management lock file")
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError as exc:
            raise ManagementError("Another action-management operation is running") from exc
        yield
    finally:
        os.close(fd)
