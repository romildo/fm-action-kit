"""Copy a single filesystem object without replacing any existing destination."""

from __future__ import annotations

import ctypes
import errno
import os
import secrets
import shutil
import stat
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime
from itertools import count

_DIR_FLAGS = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
_STAGE_PREFIX = ".fm-action-kit-"
_RENAME_NOREPLACE = 1

NAMING_STRATEGIES = ("timestamp", "numbered")
DEFAULT_NAMING = "timestamp"
# Recognize conventional compressed tar/cpio archive extensions, not
# arbitrary dotted filename components. Compare case-insensitively but
# preserve the source spelling in the resulting name.
_COMPOUND_SUFFIXES = frozenset(
    f".{archive}.{compression}"
    for archive in ("tar", "cpio")
    for compression in ("gz", "bz2", "xz", "zst", "z", "lz", "lzma", "lzo", "lz4")
)


class DuplicateError(ValueError):
    """An unsafe or unsupported duplication request."""


def _identity(info: os.stat_result) -> tuple[int, int]:
    return info.st_dev, info.st_ino


def _unchanged(before: os.stat_result, after: os.stat_result) -> None:
    if (
        _identity(before) != _identity(after)
        or before.st_mode != after.st_mode
        or before.st_mtime_ns != after.st_mtime_ns
        or before.st_ctime_ns != after.st_ctime_ns
        or before.st_size != after.st_size
    ):
        raise DuplicateError("Source changed during duplication")


@contextmanager
def _open(name: str, flags: int, *, parent: int | None = None,
          mode: int = 0o600) -> Iterator[int]:
    fd = os.open(name, flags, mode, dir_fd=parent)
    try:
        yield fd
    finally:
        os.close(fd)


def _metadata(fd: int, info: os.stat_result) -> None:
    # Do not reproduce setuid/setgid bits or ownership. A newly created copy
    # belongs to the invoking user and the destination directory's group.
    os.fchmod(fd, info.st_mode & 0o777)
    os.utime(fd, ns=(info.st_atime_ns, info.st_mtime_ns))


def _copy_object(
    source_parent: int, source_name: str, dest_parent: int, dest_name: str,
    forbidden: frozenset[tuple[int, int]], expected: os.stat_result | None = None,
) -> None:
    info = os.stat(source_name, dir_fd=source_parent, follow_symlinks=False)
    if expected is not None:
        _unchanged(expected, info)
    if stat.S_ISLNK(info.st_mode):
        target = os.readlink(source_name, dir_fd=source_parent)
        _unchanged(info, os.stat(source_name, dir_fd=source_parent, follow_symlinks=False))
        os.symlink(target, dest_name, dir_fd=dest_parent)
        os.utime(dest_name, ns=(info.st_atime_ns, info.st_mtime_ns),
                 dir_fd=dest_parent, follow_symlinks=False)
    elif stat.S_ISREG(info.st_mode):
        # NOFOLLOW prevents substituting a symlink between lstat and open;
        # NONBLOCK avoids hanging if a regular file is replaced by a FIFO.
        with _open(source_name, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK,
                   parent=source_parent) as source:
            _unchanged(info, os.fstat(source))
            with _open(dest_name, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                       parent=dest_parent) as dest:
                # The context managers above own the descriptors.
                with (
                    os.fdopen(source, "rb", closefd=False) as reader,
                    os.fdopen(dest, "wb", closefd=False) as writer,
                ):
                    shutil.copyfileobj(reader, writer)
                _unchanged(info, os.fstat(source))
                _metadata(dest, info)
    elif stat.S_ISDIR(info.st_mode):
        if _identity(info) in forbidden:
            raise DuplicateError("Directory cycle or staging directory encountered")
        with _open(source_name, _DIR_FLAGS, parent=source_parent) as source:
            _unchanged(info, os.fstat(source))
            os.mkdir(dest_name, 0o700, dir_fd=dest_parent)
            with _open(dest_name, _DIR_FLAGS, parent=dest_parent) as dest:
                for child in os.listdir(source):
                    _copy_object(source, child, dest, child, forbidden | {_identity(info)})
                _unchanged(info, os.fstat(source))
                _metadata(dest, info)
    else:
        raise DuplicateError(f"Unsupported filesystem object: {source_name!r}")


def _remove_staged(parent: int, name: str) -> None:
    """Remove only a private staged copy, including read-only directories."""
    try:
        info = os.stat(name, dir_fd=parent, follow_symlinks=False)
    except FileNotFoundError:
        return
    if stat.S_ISDIR(info.st_mode):
        # The private tree was created by this process. Restore access before
        # removing copied directories that had restrictive source permissions.
        os.chmod(name, 0o700, dir_fd=parent, follow_symlinks=False)
        with _open(name, _DIR_FLAGS, parent=parent) as directory:
            for child in os.listdir(directory):
                _remove_staged(directory, child)
        os.rmdir(name, dir_fd=parent)
    else:
        os.unlink(name, dir_fd=parent)


@contextmanager
def _staging(parent: int) -> Iterator[int]:
    while True:
        name = _STAGE_PREFIX + secrets.token_hex(12)
        try:
            os.mkdir(name, 0o700, dir_fd=parent)
        except FileExistsError:
            continue
        break
    try:
        with _open(name, _DIR_FLAGS, parent=parent) as stage:
            try:
                yield stage
            finally:
                _remove_staged(stage, "item")
    finally:
        os.rmdir(name, dir_fd=parent)


def _rename_noreplace(source: int, name: str, dest: int, candidate: str) -> None:
    """Linux's atomic non-replacing rename; never fall back to os.rename."""
    libc = ctypes.CDLL(None, use_errno=True)
    try:
        rename = libc.renameat2
    except AttributeError as exc:
        raise DuplicateError("renameat2 is unavailable; refusing an unsafe fallback") from exc
    rename.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int,
                       ctypes.c_char_p, ctypes.c_uint]
    rename.restype = ctypes.c_int
    if rename(source, os.fsencode(name), dest, os.fsencode(candidate), _RENAME_NOREPLACE):
        code = ctypes.get_errno()
        if code in (errno.ENOSYS, errno.EINVAL, errno.EOPNOTSUPP):
            raise DuplicateError(
                "Filesystem does not support atomic non-replacing rename; no copy published"
            )
        raise OSError(code, os.strerror(code), candidate)


def _check_selection(parent: int, name: str, info: os.stat_result) -> None:
    """Thunar selection launches run in the parent; background runs in the item."""
    cwd = os.stat(".")
    if _identity(os.fstat(parent)) != _identity(cwd):
        raise DuplicateError("Refused background or ambiguous invocation (not in selected parent)")
    # A link or mount alias to the working directory is indistinguishable
    # from a folder-background invocation. Refuse even an actual selection
    # in that ambiguous case. Dangling and cyclic links remain copyable.
    resolved = info
    if stat.S_ISLNK(info.st_mode):
        try:
            resolved = os.stat(name, dir_fd=parent)
        except OSError as exc:
            if exc.errno not in (errno.ENOENT, errno.ENOTDIR, errno.ELOOP):
                raise
    if _identity(resolved) == _identity(cwd):
        raise DuplicateError("Refused background or ambiguous invocation (item is current folder)")


def _split_name(name: str, *, directory: bool) -> tuple[str, str]:
    if directory:
        return name, ""
    # Do not consume the entire name as an extension (e.g. ".tar.gz").
    for suffix in _COMPOUND_SUFFIXES:
        if len(name) > len(suffix) and name.lower().endswith(suffix):
            return name[:-len(suffix)], name[-len(suffix):]
    return os.path.splitext(name)


def _timestamp() -> str:
    return datetime.now(UTC).astimezone().strftime("%Y-%m-%d.%H:%M:%S")


def duplicate(
    path: str | os.PathLike[str], *, naming: str = DEFAULT_NAMING,
    selection_parent_cwd: bool = False,
) -> str:
    """Copy one named file, directory or link; return the published sibling path.

    No source link is dereferenced for copying. All data is staged privately
    before an atomic, non-replacing rename tries unique destination names.
    The helper does not promise a snapshot of concurrent source mutations.
    """
    if naming not in NAMING_STRATEGIES:
        raise DuplicateError(f"Unsupported naming strategy: {naming!r}")
    source = os.fspath(path)
    if selection_parent_cwd and not os.path.isabs(source):
        raise DuplicateError("File-manager invocation requires an absolute path")
    # Strip trailing slashes rather than resolving the final symlink; never
    # normalize '..' across a symlink in the parent portion of the path.
    parent_path, name = os.path.split(source.rstrip("/"))
    if name in ("", ".", ".."):
        raise DuplicateError("A named filesystem object is required (not root, '.' or '..')")
    with _open(parent_path or ".", os.O_RDONLY | os.O_DIRECTORY) as parent:
        info = os.stat(name, dir_fd=parent, follow_symlinks=False)
        if not (stat.S_ISREG(info.st_mode) or stat.S_ISDIR(info.st_mode)
                or stat.S_ISLNK(info.st_mode)):
            raise DuplicateError(f"Unsupported filesystem object: {name!r}")
        if selection_parent_cwd:
            _check_selection(parent, name, info)
        stem, suffix = _split_name(name, directory=stat.S_ISDIR(info.st_mode))
        # Capture local time once, before copying. A retry after the next
        # second (or a clock change) still uses the original timestamp.
        label = f"{stem}.{_timestamp()}" if naming == "timestamp" else f"{stem}-copy"
        with _staging(parent) as stage:
            _copy_object(parent, name, stage, "item", frozenset({_identity(os.fstat(stage))}), info)
            for number in count(1):
                if naming == "timestamp":
                    discriminator = "" if number == 1 else f"-{number}"
                else:
                    discriminator = str(number)
                candidate = f"{label}{discriminator}{suffix}"
                try:
                    _rename_noreplace(stage, "item", parent, candidate)
                except FileExistsError:
                    continue
                return os.path.join(parent_path, candidate)
    raise AssertionError("Unreachable")
