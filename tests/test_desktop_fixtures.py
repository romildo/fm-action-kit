"""Exercise fixture creation and native probe generation without a GUI."""

import json
import os
import struct
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from fm_action_kit.backends.pcmanfm_qt import PcmanfmQtBackend
from fm_action_kit.backends.thunar import ThunarBackend
from fm_action_kit.loader import load_catalog

SCRIPT = Path(__file__).parent / "desktop" / "prepare.py"
LITERAL = "literal: 100% café's value"


class DesktopFixturesTests(unittest.TestCase):
    def test_disposable_fixtures_and_probes(self):
        with tempfile.TemporaryDirectory() as tmp:
            parent = Path(tmp)
            sentinel = parent / "untouched"
            sentinel.write_text("original")
            roots = [
                Path(subprocess.check_output(
                    [sys.executable, str(SCRIPT), "--parent", tmp], text=True
                ).strip())
                for _ in range(2)
            ]
            self.assertNotEqual(*roots)
            self.assertEqual(sentinel.read_text(), "original")
            for root in roots:
                self.assertEqual(root.parent, parent.resolve())
                self.assertEqual(root.stat().st_mode & 0o777, 0o700)
                selection = root / "selection"
                self.assertEqual(len(list(selection.glob("*.txt"))), 4)
                self.assertTrue((selection / "-café's 100%.txt").is_file())
                self.assertEqual(len([p for p in selection.iterdir() if p.is_dir()]), 4)
                self.assertEqual(os.readlink(root / "links" / "dangling"), "nonexistent")
                self.assertEqual(os.readlink(root / "links" / "loop"), "loop")
                self.assertEqual((root / "links" / "file-link").resolve(), selection / "a.txt")
                for name, dimensions in (("image2.png", (300, 200)), ("image10.png", (200, 300))):
                    data = (root / "images" / name).read_bytes()
                    self.assertEqual(data[:8], b"\x89PNG\r\n\x1a\n")
                    self.assertEqual(struct.unpack(">II", data[16:24]), dimensions)
                self.assertFalse((root / "intentionally-missing-executable").exists())
                catalog = load_catalog(root / "probes")
                for backend, expected in ((PcmanfmQtBackend(), 2), (ThunarBackend(), 1)):
                    result = backend.generate(catalog.actions)
                    self.assertEqual(len(result.artifacts), expected)
                    self.assertEqual(result.skipped_action_ids, ())
                    self.assertEqual(len(result.generated_action_ids), 2)

                path = selection / "-café's 100%.txt"
                subprocess.run(
                    [sys.executable, str(root / "probe.py"), "desktop-test-argv", LITERAL, str(path)],
                    cwd=root, check=True,
                )
                records = (root / "argv.jsonl").read_text(encoding="utf-8").splitlines()
                self.assertEqual(len(records), 1)
                self.assertEqual(json.loads(records[0]), {
                    "cwd": str(root), "argv": ["desktop-test-argv", LITERAL, str(path)]
                })
