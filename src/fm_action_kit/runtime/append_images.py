"""Join static local raster images without overwriting any existing path."""

from __future__ import annotations

import os
import re
import stat
import subprocess
import tempfile
import time
from collections.abc import Iterable
from datetime import UTC, datetime
from itertools import count
from pathlib import Path

IMAGE_CLIENT = "magick"
DIRECTIONS = ("vertical", "horizontal")
ALIGNMENTS = ("start", "center", "end")
ORDERS = ("input", "natural")
MAX_IMAGES = 128
_MAX_INPUT_BYTES = 512 * 1024 * 1024
_MAX_DIMENSION = 32768
_MAX_PIXELS = 100_000_000
_OUTPUT_FORMATS = {".png": "PNG", ".jpg": "JPEG", ".jpeg": "JPEG", ".webp": "WEBP"}
_ROTATED = {"LeftTop", "RightTop", "RightBottom", "LeftBottom"}
_LIMITS = (
    "-limit", "width", str(_MAX_DIMENSION), "-limit", "height", str(_MAX_DIMENSION),
    "-limit", "list-length", str(MAX_IMAGES), "-limit", "memory", "256MiB",
    "-limit", "map", "512MiB", "-limit", "disk", "1GiB",
    "-limit", "thread", "2", "-regard-warnings",
)


class AppendImagesError(ValueError):
    """An invalid image composition or unsafe output request."""


def _natural_key(path: Path) -> tuple:
    # Numeric tokens compare by numeric magnitude without converting
    # arbitrary-length strings to integers. Original spelling breaks ties.
    parts = re.split(r"([0-9]+)", path.name.casefold())
    tokens = tuple(
        (1, len(part.lstrip("0")), part.lstrip("0")) if i % 2 else (0, part)
        for i, part in enumerate(parts)
    )
    return tokens, path.name, str(path)


def _background(value: str) -> str:
    if value.casefold() in {"none", "transparent"}:
        return "none"
    # Deliberately limit syntax: no ImageMagick indirect reads, pseudo-images,
    # filename references, or values that can be parsed as options.
    if not re.fullmatch(r"[A-Za-z][A-Za-z0-9]*|#[0-9A-Fa-f]{6}(?:[0-9A-Fa-f]{2})?", value):
        raise AppendImagesError("Background must be a color name, #RRGGBB, or #RRGGBBAA")
    return value


def _coder(path: Path) -> str:
    """Choose an explicit raster decoder from bytes, not a user file name."""
    with path.open("rb") as stream:
        header = stream.read(32)
        if header.startswith(b"\x89PNG\r\n\x1a\n"):
            # The PNG decoder may silently ignore APNG animation. Reject
            # the animation control chunk before the first image data.
            stream.seek(8)
            while chunk := stream.read(8):
                if len(chunk) != 8:
                    break
                length = int.from_bytes(chunk[:4], "big")
                kind = chunk[4:]
                if kind == b"acTL":
                    raise AppendImagesError("Animated PNG is not supported")
                if kind in {b"IDAT", b"IEND"}:
                    break
                stream.seek(length + 4, os.SEEK_CUR)
            return "PNG"
        if header.startswith(b"\xff\xd8\xff"):
            return "JPEG"
        if header.startswith((b"GIF87a", b"GIF89a")):
            return "GIF"
        if header[:4] == b"RIFF" and header[8:12] == b"WEBP":
            if header[12:16] == b"VP8X" and len(header) > 20 and header[20] & 2:
                raise AppendImagesError("Animated WebP is not supported")
            return "WEBP"
        if header.startswith(b"BM"):
            return "BMP"
        if header.startswith((b"II*\x00", b"MM\x00*", b"II+\x00", b"MM\x00+")):
            return "TIFF"
    raise AppendImagesError("Unsupported raster format (expected PNG, JPEG, GIF, WebP, BMP or TIFF)")


def _snapshot(source: Path, dest: Path, remaining: int) -> int:
    """Copy a bounded regular-file snapshot under an application-owned name."""
    before = source.stat()
    if not stat.S_ISREG(before.st_mode):
        raise AppendImagesError(f"Not a regular image file: {str(source)!r}")
    # NONBLOCK avoids hanging if a file is swapped for a FIFO.
    fd = os.open(source, os.O_RDONLY | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as reader:
        current = os.fstat(reader.fileno())
        if not stat.S_ISREG(current.st_mode) or not os.path.samestat(before, current):
            raise AppendImagesError(f"Input changed: {str(source)!r}")
        if current.st_size > remaining:
            raise AppendImagesError("Total input size exceeds 512 MiB")
        copied = 0
        with dest.open("xb") as writer:
            while block := reader.read(1024 * 1024):
                copied += len(block)
                if copied > remaining:
                    raise AppendImagesError("Total input size exceeds 512 MiB")
                writer.write(block)
        after = os.fstat(reader.fileno())
        if (after.st_size, after.st_mtime_ns, after.st_ctime_ns) != (
            current.st_size, current.st_mtime_ns, current.st_ctime_ns
        ) or copied != current.st_size:
            raise AppendImagesError(f"Input changed during read: {str(source)!r}")
    return copied


def _magick(args: list[str], stage: Path, deadline: float) -> str:
    timeout = deadline - time.monotonic()
    if timeout <= 0:
        raise AppendImagesError("Image processing timed out")
    try:
        result = subprocess.run(
            [IMAGE_CLIENT, *args], cwd=stage, capture_output=True,
            text=True, errors="replace", check=True, timeout=timeout,
            env={**os.environ, "MAGICK_TEMPORARY_PATH": str(stage)},
        )
    except FileNotFoundError as exc:
        raise AppendImagesError("Required executable unavailable: magick (ImageMagick 7)") from exc
    except subprocess.TimeoutExpired as exc:
        raise AppendImagesError("Image processing timed out") from exc
    except subprocess.CalledProcessError as exc:
        raise AppendImagesError(
            f"ImageMagick failed (exit {exc.returncode}): {exc.stderr.strip()[:2000]}"
        ) from exc
    return result.stdout


def _size(filename: str, stage: Path, deadline: float, *, orient: bool = False) -> tuple[int, int]:
    result = _magick(
        ["identify", *_LIMITS, "-ping", "-format", "%w %h %[orientation]\\n", filename],
        stage, deadline,
    )
    lines = result.splitlines()
    if len(lines) != 1:
        raise AppendImagesError("Animated or multi-page images are not supported")
    fields = lines[0].split()
    if len(fields) != 3 or not all(part.isascii() and part.isdigit() for part in fields[:2]):
        raise AppendImagesError("ImageMagick returned invalid dimensions")
    width, height = map(int, fields[:2])
    if min(width, height) <= 0 or max(width, height) > _MAX_DIMENSION:
        raise AppendImagesError("Image dimensions exceed safe limits")
    if orient and fields[2] in _ROTATED:
        width, height = height, width
    return width, height


def _canvas(sizes: list[tuple[int, int]], direction: str) -> tuple[int, int]:
    if direction == "vertical":
        size = max(w for w, _ in sizes), sum(h for _, h in sizes)
    else:
        size = sum(w for w, _ in sizes), max(h for _, h in sizes)
    if max(size) > _MAX_DIMENSION or size[0] * size[1] > _MAX_PIXELS:
        raise AppendImagesError("Joined image exceeds the dimension or 100-megapixel limit")
    return size


def _publish(result: Path, parent: Path, explicit: Path | None, direction: str,
             timestamp: str) -> Path:
    # A hard link on the destination filesystem publishes the complete
    # regular file atomically with no replace. Do not fall back to a
    # replacing rename or to a visible partial copy.
    if explicit is not None:
        os.link(result, explicit, follow_symlinks=False)
        return explicit
    for number in count(1):
        suffix = "" if number == 1 else f"-{number}"
        candidate = parent / f"joined-{direction}.{timestamp}{suffix}.png"
        try:
            os.link(result, candidate, follow_symlinks=False)
        except FileExistsError:
            continue
        return candidate
    raise AssertionError("Unreachable")


def _resolve_parent(path: Path) -> Path:
    # Path.resolve(strict=True) raises RuntimeError for symlink loops on
    # Python 3.11/3.12 and OSError on newer Python versions.
    try:
        parent = path.resolve(strict=True)
        if not parent.is_dir():
            raise AppendImagesError(f"Not a directory: {str(path)!r}")
        return parent
    except (OSError, RuntimeError) as exc:
        raise AppendImagesError(f"Cannot resolve directory {str(path)!r}: {exc}") from exc


def append_images(
    paths: Iterable[str | os.PathLike[str]], *, direction: str = "vertical",
    output: str | os.PathLike[str] | None = None, align: str = "start",
    background: str = "none", order: str = "input",
) -> Path:
    """Join images, returning the published output path."""
    sources = [Path(path) for path in paths]
    if not 2 <= len(sources) <= MAX_IMAGES:
        raise AppendImagesError(f"Select between 2 and {MAX_IMAGES} images")
    if direction not in DIRECTIONS or align not in ALIGNMENTS or order not in ORDERS:
        raise AppendImagesError("Unsupported direction, alignment or ordering")
    if order == "natural":
        sources.sort(key=_natural_key)
    color = _background(background)
    explicit = None
    if output is None:
        parents = {_resolve_parent(p.parent) for p in sources}
        if len(parents) != 1:
            raise AppendImagesError("Images are in different directories; specify --output")
        parent = parents.pop()
        coder = "PNG"
    else:
        requested = Path(output)
        parent = _resolve_parent(requested.parent)
        explicit = parent / requested.name
        coder = _OUTPUT_FORMATS.get(explicit.suffix.lower())
        if coder is None:
            raise AppendImagesError("Output extension must be .png, .jpg, .jpeg or .webp")
        if os.path.lexists(explicit):
            raise FileExistsError(f"Output already exists: {explicit}")
    if coder == "JPEG" and (
        color == "none" or (len(color) == 9 and color.startswith("#") and color[-2:].lower() != "ff")
    ):
        raise AppendImagesError("JPEG requires an opaque --background (for example white)")
    timestamp = datetime.now(UTC).astimezone().strftime("%Y-%m-%d.%H:%M:%S")
    gravity = {
        "vertical": {"start": "west", "center": "center", "end": "east"},
        "horizontal": {"start": "north", "center": "center", "end": "south"},
    }[direction][align]
    with tempfile.TemporaryDirectory(prefix=".fm-action-kit-append-", dir=parent) as temporary:
        stage = Path(temporary)
        filenames = []
        sizes = []
        remaining = _MAX_INPUT_BYTES
        deadline = time.monotonic() + 120
        for i, source in enumerate(sources):
            staged = stage / f"input-{i}"
            remaining -= _snapshot(source, staged, remaining)
            try:
                filename = f"{_coder(staged)}:{staged.name}"
                sizes.append(_size(filename, stage, deadline, orient=True))
            except AppendImagesError as exc:
                raise AppendImagesError(f"{str(source)!r}: {exc}") from exc
            filenames.append(filename)
        expected = _canvas(sizes, direction)
        options = []
        if coder == "JPEG":
            options = ["-alpha", "remove", "-alpha", "off", "-quality", "92"]
        elif coder == "WEBP":
            options = ["-define", "webp:lossless=true"]
        result = stage / "result"
        _magick(
            [*_LIMITS, *filenames, "-auto-orient", "+repage", "-colorspace", "sRGB",
             "-alpha", "on", "-background", color, "-gravity", gravity,
             "-append" if direction == "vertical" else "+append",
             "-strip", *options, f"{coder}:{result.name}"],
            stage, deadline,
        )
        if _size(f"{coder}:{result.name}", stage, deadline) != expected:
            raise AppendImagesError("Joined image dimensions do not match the expected canvas")
        if not stat.S_ISREG(result.lstat().st_mode):
            raise AppendImagesError("ImageMagick did not produce a regular output file")
        return _publish(result, parent, explicit, direction, timestamp)
