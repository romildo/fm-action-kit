"""Runtime helper operation, dispatch, and conservative native integration."""

import errno
import io
import os
import stat
import tempfile
import unittest
from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stderr, redirect_stdout
from dataclasses import replace
from functools import partial
from pathlib import Path
from unittest.mock import patch

from fm_action_kit.backends import Compatibility, Feature
from fm_action_kit.backends.pcmanfm_qt import PcmanfmQtBackend
from fm_action_kit.backends.thunar import ThunarBackend
from fm_action_kit.cli import main
from fm_action_kit.loader import load_catalog
from fm_action_kit.model import Context, Helper, Kind, RefArgument, Reference, SelectionCount
from fm_action_kit.runtime.duplicate import DuplicateError, _rename_noreplace, duplicate

STAMP = "2026-12-18.11:30:45"
STAMP_PATCH = "fm_action_kit.runtime.duplicate._timestamp"


class DuplicateOperationTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def make_file(self, name="report.tar.gz", data=b"original"):
        path = self.root / name
        path.write_bytes(data)
        return path

    def assert_no_stage(self):
        self.assertEqual(list(self.root.glob(".fm-action-kit-*")), [])

    def test_numbered_compound_suffix_and_collisions(self):
        source = self.make_file()
        occupied = self.make_file("report-copy1.tar.gz", b"existing")
        dangling = self.root / "report-copy2.tar.gz"
        dangling.symlink_to("missing")
        (self.root / "report-copy3.tar.gz").mkdir()
        result = Path(duplicate(source, naming="numbered"))
        self.assertEqual(result.name, "report-copy4.tar.gz")
        self.assertEqual(result.read_bytes(), b"original")
        self.assertEqual(source.read_bytes(), b"original")
        self.assertEqual(occupied.read_bytes(), b"existing")
        self.assertEqual(os.readlink(dangling), "missing")
        self.assertTrue((self.root / "report-copy3.tar.gz").is_dir())
        self.assert_no_stage()

    def test_unusual_names_and_dotfiles(self):
        for source_name, expected in (
            (".bashrc", ".bashrc-copy1"), (".config.txt", ".config-copy1.txt"),
            ("file.", "file-copy1."), ("a=b, 'ação' %F\n", "a=b, 'ação' %F\n-copy1"),
            ("-flag", "-flag-copy1"),
        ):
            with self.subTest(name=source_name):
                source = self.make_file(source_name)
                result = Path(duplicate(source, naming="numbered"))
                self.assertEqual(result.name, expected)
                self.assertEqual(result.read_bytes(), b"original")

    def test_directory_name_metadata_and_links(self):
        source = self.root / "project.v1"
        source.mkdir()
        sub = source / "sub"
        sub.mkdir()
        file = sub / "file.txt"
        file.write_text("data")
        file.chmod(0o640)
        os.utime(file, ns=(1_700_000_000_000_000_000, 1_700_000_010_000_000_000))
        (sub / "relative").symlink_to("../missing")
        (source / "loop").symlink_to("loop")
        (source / "directory-link").symlink_to("sub", target_is_directory=True)
        sub.chmod(0o550)
        self.addCleanup(lambda: sub.chmod(0o700))
        source.chmod(0o750)
        before = source.stat()
        result = Path(duplicate(source, naming="numbered"))
        self.addCleanup(lambda: (result / "sub").chmod(0o700))
        self.assertEqual(result.name, "project.v1-copy1")
        self.assertEqual(stat.S_IMODE(result.stat().st_mode), 0o750)
        self.assertEqual(result.stat().st_mtime_ns, before.st_mtime_ns)
        self.assertEqual(stat.S_IMODE((result / "sub").stat().st_mode), 0o550)
        copied = result / "sub" / "file.txt"
        self.assertEqual(stat.S_IMODE(copied.stat().st_mode), 0o640)
        self.assertEqual(copied.stat().st_mtime_ns, file.stat().st_mtime_ns)
        self.assertEqual(copied.read_text(), "data")
        self.assertEqual(os.readlink(result / "sub" / "relative"), "../missing")
        self.assertEqual(os.readlink(result / "loop"), "loop")
        self.assertEqual(os.readlink(result / "directory-link"), "sub")
        self.assert_no_stage()

    def test_copy_symlink_objects_never_dereferences_target(self):
        source = self.root / "link.dir"
        (self.root / "real.dir").mkdir()
        source.symlink_to("real.dir", target_is_directory=True)
        result = Path(duplicate(str(source) + "/", naming="numbered"))
        self.assertEqual(result.name, "link-copy1.dir")
        self.assertTrue(result.is_symlink())
        self.assertEqual(os.readlink(result), "real.dir")
        dangling = self.root / "dangling"
        dangling.symlink_to("not-present")
        copy = Path(duplicate(dangling))
        self.assertEqual(os.readlink(copy), "not-present")
        self.assertFalse(copy.exists())

    def test_preserves_normal_permissions_but_not_privilege_bits(self):
        source = self.make_file("executable")
        source.chmod(0o6751)
        result = Path(duplicate(source, naming="numbered"))
        self.assertEqual(stat.S_IMODE(result.stat().st_mode), 0o751)

    def test_special_objects_root_and_missing_are_refused(self):
        fifo = self.root / "pipe"
        os.mkfifo(fifo)
        for path in (fifo, "/", ".", "..", self.root / "missing"):
            with self.subTest(path=path), self.assertRaises((DuplicateError, OSError)):
                duplicate(path)
        self.assertEqual(sorted(p.name for p in self.root.iterdir()), ["pipe"])

    def test_nested_special_object_aborts_and_cleans_stage(self):
        source = self.root / "tree"
        source.mkdir()
        (source / "ordinary").write_text("data")
        os.mkfifo(source / "pipe")
        with self.assertRaisesRegex(DuplicateError, "Unsupported"):
            duplicate(source)
        self.assertEqual(list(self.root.iterdir()), [source])

    def test_failure_to_publish_never_falls_back_or_leaves_copy(self):
        source = self.root / "folder"
        source.mkdir()
        sub = source / "readonly"
        sub.mkdir()
        (sub / "content").write_text("data")
        sub.chmod(0o550)
        self.addCleanup(lambda: sub.chmod(0o700))
        with (
            patch("fm_action_kit.runtime.duplicate._rename_noreplace",
                  side_effect=OSError(errno.EOPNOTSUPP, "unsupported")),
            self.assertRaises(OSError),
        ):
            duplicate(source)
        self.assertEqual(list(self.root.iterdir()), [source])

    def test_atomic_publication_handles_late_collision(self):
        source = self.make_file("file.txt")
        candidate = self.root / "file-copy1.txt"
        attempted = []

        def competitor(srcfd, name, dstfd, dest):
            attempted.append(dest)
            if len(attempted) == 1:
                self.assertFalse(candidate.exists())
                candidate.symlink_to("not-present")
            return _rename_noreplace(srcfd, name, dstfd, dest)

        with patch("fm_action_kit.runtime.duplicate._rename_noreplace", side_effect=competitor):
            result = Path(duplicate(source, naming="numbered"))
        self.assertEqual(attempted, ["file-copy1.txt", "file-copy2.txt"])
        self.assertTrue(candidate.is_symlink())
        self.assertEqual(result.read_bytes(), b"original")
        self.assert_no_stage()

    def test_concurrent_copies_have_distinct_complete_destinations(self):
        source = self.make_file("large.bin", b"abcdef" * 100_000)
        for strategy, names in (
            ("numbered", {f"large-copy{i}.bin" for i in range(1, 9)}),
            ("timestamp", {f"large.{STAMP}.bin"} |
             {f"large.{STAMP}-{i}.bin" for i in range(2, 9)}),
        ):
            with (
                self.subTest(strategy=strategy),
                patch(STAMP_PATCH, return_value=STAMP),
                ThreadPoolExecutor(max_workers=8) as pool,
            ):
                paths = list(pool.map(partial(duplicate, naming=strategy), [source] * 8))
                self.assertEqual(len(set(paths)), 8)
                self.assertEqual({Path(p).name for p in paths}, names)
                self.assertTrue(all(Path(p).read_bytes() == source.read_bytes() for p in paths))
                self.assert_no_stage()

    def test_timestamp_default_preserves_extensions_and_directory_names(self):
        for name, expected in (
            ("f.tar.gz", f"f.{STAMP}.tar.gz"),
            ("f.TAR.XZ", f"f.{STAMP}.TAR.XZ"),
            ("f.tar.zst", f"f.{STAMP}.tar.zst"),
            ("f.cpio.bz2", f"f.{STAMP}.cpio.bz2"),
            ("report.v2.pdf", f"report.v2.{STAMP}.pdf"),
            (".bash_history", f".bash_history.{STAMP}"),
            (".config.txt", f".config.{STAMP}.txt"),
            (".tar.gz", f".tar.{STAMP}.gz"),
            ("f.custom.ext", f"f.custom.{STAMP}.ext"),
        ):
            with self.subTest(name=name), patch(STAMP_PATCH, return_value=STAMP):
                source = self.make_file(name)
                result = Path(duplicate(source))
                self.assertEqual(result.name, expected)
                self.assertEqual(result.read_bytes(), b"original")
        directory = self.root / "project.tar.gz"
        directory.mkdir()
        with patch(STAMP_PATCH, return_value=STAMP):
            self.assertEqual(Path(duplicate(directory)).name, f"project.tar.gz.{STAMP}")

    def test_timestamp_collisions_reuse_original_time_including_late_collision(self):
        source = self.make_file("archive.tar.gz")
        first = self.make_file(f"archive.{STAMP}.tar.gz", b"existing")
        late = self.root / f"archive.{STAMP}-2.tar.gz"
        third = self.root / f"archive.{STAMP}-3.tar.gz"
        third.mkdir()
        attempted = []

        def competitor(srcfd, name, dstfd, dest):
            attempted.append(dest)
            if dest == late.name:
                late.symlink_to("missing")
            return _rename_noreplace(srcfd, name, dstfd, dest)

        with (
            patch(STAMP_PATCH, return_value=STAMP) as clock,
            patch("fm_action_kit.runtime.duplicate._rename_noreplace", side_effect=competitor),
        ):
            result = Path(duplicate(source))
        clock.assert_called_once_with()
        self.assertEqual(attempted, [
            first.name, late.name, third.name, f"archive.{STAMP}-4.tar.gz",
        ])
        self.assertEqual(result.name, f"archive.{STAMP}-4.tar.gz")
        self.assertEqual(first.read_bytes(), b"existing")
        self.assertEqual(os.readlink(late), "missing")
        self.assertTrue(third.is_dir())
        self.assertEqual(result.read_bytes(), b"original")
        self.assert_no_stage()

    def test_invalid_naming_rejected_without_staging(self):
        source = self.make_file()
        with self.assertRaisesRegex(DuplicateError, "Unsupported naming strategy"):
            duplicate(source, naming="invalid")
        self.assertEqual(list(self.root.iterdir()), [source])

    def test_parent_symlink_dotdot_resolved_by_filesystem_not_string(self):
        real = self.root / "real"
        real.mkdir()
        (real / "child").mkdir()
        (real / "file.txt").write_text("real")
        (self.root / "entry").symlink_to(real / "child", target_is_directory=True)
        (self.root / "file.txt").write_text("wrong")
        result = Path(duplicate(str(self.root / "entry" / ".." / "file.txt"), naming="numbered"))
        self.assertEqual(result.read_text(), "real")
        self.assertEqual((real / "file-copy1.txt").read_text(), "real")
        self.assertFalse((self.root / "file-copy1.txt").exists())

    def test_source_change_refused_during_copy(self):
        source = self.make_file()
        from shutil import copyfileobj

        def modify(reader, writer):
            copyfileobj(reader, writer)
            source.write_bytes(b"changed")

        with (
            patch("fm_action_kit.runtime.duplicate.shutil.copyfileobj", side_effect=modify),
            self.assertRaisesRegex(DuplicateError, "changed"),
        ):
            duplicate(source)
        self.assertEqual(list(self.root.iterdir()), [source])


class DuplicateDispatchTests(unittest.TestCase):
    @staticmethod
    def invoke(*args):
        stdout, stderr = io.StringIO(), io.StringIO()
        with redirect_stdout(stdout), redirect_stderr(stderr):
            code = main(["run-helper", *args])
        return code, stdout.getvalue(), stderr.getvalue()

    def test_explicit_helper_runs_without_catalog_read(self):
        with tempfile.TemporaryDirectory() as tmp:
            source = Path(tmp) / "-document.txt"
            source.write_text("content")
            with (
                patch("fm_action_kit.cli.load_catalog", side_effect=AssertionError),
                patch(STAMP_PATCH, return_value=STAMP),
            ):
                code, output, error = self.invoke("duplicate", "--", str(source))
            self.assertEqual((code, error), (0, ""))
            self.assertEqual(Path(output.strip()).name, f"-document.{STAMP}.txt")
            self.assertEqual(Path(output.strip()).read_text(), "content")
            code, output, error = self.invoke("duplicate", "--naming", "numbered", "--", str(source))
            self.assertEqual((code, error), (0, ""))
            self.assertEqual(Path(output.strip()).name, "-document-copy1.txt")

    def test_failure_reports_nonzero_and_unknown_helper_is_rejected(self):
        code, output, error = self.invoke("duplicate", "--", "/")
        self.assertEqual(code, 1)
        self.assertEqual(output, "")
        self.assertIn("named filesystem object", error)
        for args in (
            ("not-registered",), ("duplicate",), ("duplicate", "--", "one", "two"),
            ("duplicate", "--naming", "invalid", "--", "one"),
        ):
            with self.subTest(args=args), self.assertRaises(SystemExit) as exc:
                self.invoke(*args)
            self.assertEqual(exc.exception.code, 2)


class HelperBackendTests(unittest.TestCase):
    def setUp(self):
        self.action = load_catalog().get("duplicate")

    def test_unrestricted_duplicate_remains_excluded_from_pcmanfm_qt(self):
        result = PcmanfmQtBackend().generate([self.action])
        self.assertEqual(result.artifacts, ())
        self.assertIn(Feature.SELECTION_ONLY, {
            d.feature for d in result.assessments[0].diagnostics
            if d.impact is Compatibility.UNSUPPORTED
        })
        self.assertNotIn(Feature.HELPER_COMMAND, {
            d.feature for d in result.assessments[0].diagnostics
            if d.impact is Compatibility.UNSUPPORTED
        })

    def test_explicit_file_only_duplicate_can_be_compiled_for_pcmanfm_qt(self):
        action = replace(self.action, match=(replace(self.action.match[0], kind=Kind.FILES),))
        result = PcmanfmQtBackend().generate([action])
        self.assertEqual(result.generated_action_ids, ("duplicate",))
        entry = result.artifacts[0].content
        self.assertIn("TryExec=fm-action-kit", entry)
        self.assertIn("Exec=fm-action-kit run-helper duplicate -- %F", entry)
        self.assertNotIn("selection-parent-cwd", entry)

    def test_nonregistered_and_invalid_signatures_fail_closed(self):
        for run in (
            Helper("unregistered", self.action.run.args),
            Helper("duplicate", ("literal",)),
            Helper("duplicate", (RefArgument(Reference.SELECTION_PATH, "prefix="),)),
        ):
            for backend in (PcmanfmQtBackend(), ThunarBackend()):
                result = backend.generate([replace(self.action, run=run)])
                self.assertEqual(result.artifacts, ())
                self.assertIn(Feature.HELPER_COMMAND, {
                    d.feature for d in result.assessments[0].diagnostics
                    if d.impact is Compatibility.UNSUPPORTED
                })

    def test_helper_cannot_be_bound_to_background_or_wrong_cardinality(self):
        clause = self.action.match[0]
        for match in (
            replace(clause, contexts=(Context.BACKGROUND,)),
            replace(clause, count=SelectionCount(2, 2)),
            replace(clause, schemes=("file", "sftp")),
        ):
            action = replace(self.action, match=(match,))
            self.assertEqual(ThunarBackend().generate([action]).artifacts, ())


if __name__ == "__main__":
    unittest.main()
