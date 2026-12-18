"""Create disposable fixtures for the manual desktop integration protocol."""

import argparse
import json
import struct
import sys
import tempfile
import zlib
from pathlib import Path

LITERAL = "literal: 100% café's value"
PROBE = """import json
import os
import sys
from pathlib import Path

log = Path(__file__).with_name("argv.jsonl")
with log.open("a", encoding="utf-8") as stream:
    stream.write(json.dumps({
        "cwd": os.getcwd(),
        "argv": sys.argv[1:],
    }, ensure_ascii=False) + "\\n")
"""


def png(path, width, height, rgb):
    """Write an opaque, solid-color RGB PNG using only the standard library."""
    def chunk(kind, data):
        return (struct.pack(">I", len(data)) + kind + data
                + struct.pack(">I", zlib.crc32(kind + data)))

    scanlines = (b"\0" + bytes(rgb) * width) * height
    path.write_bytes(
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(scanlines))
        + chunk(b"IEND", b"")
    )


def prepare(parent=None):
    root = Path(tempfile.mkdtemp(prefix="fm-action-kit-desktop-", dir=parent)).resolve()
    selection = root / "selection"
    images = root / "images"
    links = root / "links"
    copies = root / "copies"
    catalog = root / "probes"
    for directory in (selection, images, links, copies, catalog):
        directory.mkdir()

    for i, name in enumerate(("a.txt", "b.txt", "-café's 100%.txt", "d.txt"), 1):
        (selection / name).write_text(f"Fixture {i}\n", encoding="utf-8")
    for i, name in enumerate(("dir-a", "dir-b", "dir-c", "dir-d"), 1):
        directory = selection / name
        directory.mkdir()
        (directory / "example.txt").write_text(f"Directory {i}\n", encoding="utf-8")

    png(images / "image2.png", 300, 200, (255, 0, 0))
    png(images / "image10.png", 200, 300, (0, 0, 255))
    (images / "not-image.txt").write_text("Not an image\n", encoding="utf-8")

    for name, target in (
        ("file-link", "../selection/a.txt"),
        ("alias-link", "../selection/a.txt"),
        ("other-link", "../selection/b.txt"),
        ("dir-link", "../selection/dir-a"),
        ("dangling", "nonexistent"),
        ("loop", "loop"),
    ):
        (links / name).symlink_to(target)
    (links / "not-link.txt").write_text("Not a link\n", encoding="utf-8")

    # The runtime helper is content-agnostic: this name exercises compound
    # extension handling without requiring a real archive.
    (copies / "sample file.tar.gz").write_text("Original fixture\n", encoding="utf-8")
    (copies / "project.v1").mkdir()
    (copies / "project.v1" / "nested").mkdir()
    (copies / "project.v1" / "nested" / "example.txt").write_text(
        "Nested fixture\n", encoding="utf-8"
    )
    (copies / "project.v1" / "link").symlink_to("nested/example.txt")
    (copies / "dangling").symlink_to("missing")

    probe_script = root / "probe.py"
    probe_script.write_text(PROBE, encoding="utf-8")
    (root / "argv.jsonl").touch()

    # JSON is valid YAML. Use explicit argv, and absolute interpreter/script
    # paths so the file manager needs no special test-only PATH entries.
    for action_id, label, missing in (
        ("desktop-test-argv", "FMAK test: record arguments", False),
        ("desktop-test-missing", "FMAK test: missing dependency", True),
    ):
        executables = [sys.executable]
        if missing:
            executables.append(str(root / "intentionally-missing-executable"))
        definition = {
            "schema_version": 1,
            "id": action_id,
            "name": {"en": label},
            "requires": {"executables": executables},
            "match": [{
                "count": {"min": 1}, "kind": "any", "schemes": ["file"],
                "contexts": ["selection", "background"],
            }],
            "run": {"argv": [
                sys.executable, str(probe_script), action_id, LITERAL,
                {"ref": "target.paths"},
            ]},
        }
        (catalog / f"{action_id}.yaml").write_text(
            json.dumps(definition, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
        )
    return root


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--parent", type=Path, help="Existing parent for the new temporary directory")
    args = parser.parse_args()
    print(prepare(args.parent))


if __name__ == "__main__":
    main()
