"""Resolve link objects and reveal their existing targets through FileManager1."""

from __future__ import annotations

import errno
import os
import stat
import subprocess
from collections.abc import Iterable
from pathlib import Path

DBUS_CLIENT = "gdbus"
_SERVICE = "org.freedesktop.FileManager1"
_OBJECT = "/org/freedesktop/FileManager1"


class FollowSymlinkError(ValueError):
    """A link cannot be resolved safely or its targets cannot be revealed."""


def resolve_targets(
    paths: Iterable[str | os.PathLike[str]], *, selection_parent_cwd: bool = False,
) -> tuple[str, ...]:
    """Validate every link, returning unique canonical file URIs in input order.

    No reveal is attempted for invalid or partially valid selections.
    """
    uris = {}
    paths = tuple(paths)
    # The background is only ever a single effective item. Multi-selection
    # cannot be that context, even if a link points back to the current folder.
    cwd = os.stat(".") if selection_parent_cwd and len(paths) == 1 else None
    for path in paths:
        source = os.fspath(path).rstrip("/")
        parent, name = os.path.split(source)
        if name in ("", ".", ".."):
            raise FollowSymlinkError("A named symbolic link is required (not root, '.' or '..')")
        if selection_parent_cwd and not os.path.isabs(source):
            raise FollowSymlinkError("File-manager invocation requires absolute paths")
        try:
            if not stat.S_ISLNK(os.lstat(source).st_mode):
                raise FollowSymlinkError(f"Not a symbolic link: {source!r}")
            # Ask the kernel to resolve the complete chain first: this also
            # rejects a link whose text ends in '/' but names a regular file.
            target_info = os.stat(source)
            if cwd is not None and (
                not os.path.samestat(os.stat(parent), cwd)
                or os.path.samestat(target_info, cwd)
            ):
                raise FollowSymlinkError(
                    "Refused background or ambiguous invocation (not in selected parent "
                    "or item is current folder)"
                )
            target = os.path.realpath(source, strict=True)
            uris[Path(target).as_uri()] = None
        except OSError as exc:
            if exc.errno == errno.ELOOP:
                message = "Circular symbolic link or too many link levels"
            elif exc.errno in (errno.ENOENT, errno.ENOTDIR):
                message = "Missing link or dangling target"
            else:
                message = exc.strerror or str(exc)
            raise FollowSymlinkError(f"{source!r}: {message}") from exc
    if not uris:
        raise FollowSymlinkError("Select at least one symbolic link")
    return tuple(uris)


def follow_symlinks(
    paths: Iterable[str | os.PathLike[str]], *, selection_parent_cwd: bool = False,
) -> None:
    """Reveal the final targets in their respective parent folders, not open them."""
    uris = resolve_targets(paths, selection_parent_cwd=selection_parent_cwd)
    # Path.as_uri percent-encodes quotes, backslashes, whitespace and even
    # undecodable filename bytes. The resulting ASCII URI strings can be
    # embedded verbatim in the explicitly typed GVariant string array.
    array = "@as [" + ", ".join(f"'{uri}'" for uri in uris) + "]"
    try:
        subprocess.run(
            [DBUS_CLIENT, "call", "--session", "--dest", _SERVICE,
             "--object-path", _OBJECT, "--method", f"{_SERVICE}.ShowItems",
             "--timeout", "15", array, "@s ''"],
            check=True, capture_output=True, text=True, errors="replace", timeout=20,
        )
    except FileNotFoundError as exc:
        raise FollowSymlinkError(f"Required executable unavailable: {DBUS_CLIENT}") from exc
    except subprocess.TimeoutExpired as exc:
        raise FollowSymlinkError("FileManager1 request timed out") from exc
    except subprocess.CalledProcessError as exc:
        detail = exc.stderr.strip()
        raise FollowSymlinkError(
            f"FileManager1.ShowItems failed (exit {exc.returncode})"
            + (f": {detail}" if detail else "")
        ) from exc
