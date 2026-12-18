"""Write a generated flat artifact set without installing or overwriting anything."""

from __future__ import annotations

import os
from pathlib import Path

from .backends import Artifact


class OutputError(OSError):
    """Generation output could not be created safely."""


def write_artifacts(output: Path, artifacts: tuple[Artifact, ...]) -> tuple[str, ...]:
    """Create new files in the named directory; refuse existing files/symlinks.

    Phase 2.2 produces flat output. Check every destination before writing,
    then use exclusive creation relative to an opened directory descriptor.
    On an unexpected I/O error, report any files created so far rather than
    deleting paths another process might have changed.
    """
    if not artifacts:
        return ()
    paths = [artifact.path for artifact in artifacts]
    if any("/" in path for path in paths) or len(set(paths)) != len(paths):
        raise OutputError("Output writer requires unique flat artifact paths")

    written: list[str] = []
    try:
        output.mkdir(parents=True, exist_ok=True)
        directory = os.open(output, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
        try:
            for path in paths:
                try:
                    os.stat(path, dir_fd=directory, follow_symlinks=False)
                except FileNotFoundError:
                    continue
                raise OutputError(f"Refusing to overwrite existing destination: {output / path}")

            for artifact in artifacts:
                fd = os.open(
                    artifact.path,
                    os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW,
                    0o644,
                    dir_fd=directory,
                )
                written.append(artifact.path)
                with os.fdopen(fd, "wb") as stream:
                    stream.write(artifact.content.encode("utf-8"))
        finally:
            os.close(directory)
    except OSError as exc:
        if written:
            raise OutputError(
                f"Output failed after creating {', '.join(written)}; "
                f"inspect the output directory for partial results: {exc}"
            ) from exc
        raise OutputError(str(exc)) from exc
    return tuple(written)
