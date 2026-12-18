"""Link resolution, helper signatures and typed D-Bus delivery."""

import ctypes
import ctypes.util
import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr
from dataclasses import replace
from pathlib import Path
from unittest.mock import patch

from fm_action_kit.backends import Compatibility
from fm_action_kit.backends.pcmanfm_qt import PcmanfmQtBackend
from fm_action_kit.backends.thunar import ThunarBackend
from fm_action_kit.cli import main
from fm_action_kit.loader import load_catalog
from fm_action_kit.model import Context, Kind, RefArgument, Reference, SelectionCount
from fm_action_kit.runtime import (
    HelperDefinitionError,
    compile_helper,
    execution_dependencies,
)
from fm_action_kit.runtime.follow_symlink import (
    FollowSymlinkError,
    follow_symlinks,
    resolve_targets,
)


class ResolveTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.target = self.root / "a ' \\ , % # á\n"
        self.target.touch()
        self.link = self.root / "link"
        self.link.symlink_to(self.target.name)

    def test_multiple_relative_absolute_chains_and_stable_deduplication(self):
        directory = self.root / "dir"
        directory.mkdir()
        link = self.root / "link-dir"
        link.symlink_to(directory)
        chain = directory / "chain"
        chain.symlink_to("../link")
        self.assertEqual(resolve_targets([chain, link, self.link]), (
            self.target.as_uri(), directory.as_uri(),
        ))

    def test_does_not_lexically_normalize_parent_symlinks(self):
        parent = self.root / "parent"
        parent.mkdir()
        nested = parent / "nested"
        nested.mkdir()
        alias = self.root / "alias"
        alias.symlink_to(nested)
        target = parent / "actual"
        target.touch()
        (parent / "shortcut").symlink_to("actual")
        self.assertEqual(resolve_targets([str(alias) + "/../shortcut"]), (target.as_uri(),))

    def test_undecodable_filename_bytes_and_trailing_slash(self):
        target = self.root / os.fsdecode(b"byte-\xff")
        target.touch()
        link = self.root / "alias"
        link.symlink_to(target)
        self.assertEqual(resolve_targets([str(link) + "/"]), (target.as_uri(),))
        self.assertIn("%FF", target.as_uri())

    def test_invalid_paths_do_not_call_dbus(self):
        dangling = self.root / "broken"
        dangling.symlink_to("absent")
        cycle = self.root / "cycle"
        cycle.symlink_to("cycle")
        cycle2 = self.root / "cycle2"
        cycle3 = self.root / "cycle3"
        cycle2.symlink_to(cycle3)
        cycle3.symlink_to(cycle2)
        invalid_dir = self.root / "invalid-dir"
        invalid_dir.symlink_to(str(self.target) + "/")
        for paths, message in (
            ([], "at least one"),
            ([self.link, self.target], "Not a symbolic link"),
            ([self.link, self.root], "Not a symbolic link"),
            ([dangling], "dangling"),
            ([cycle], "Circular"),
            ([cycle2], "Circular"),
            ([invalid_dir], "dangling"),
            (["/"], "named symbolic link"),
            (["."], "named symbolic link"),
            ([".."], "named symbolic link"),
        ):
            with self.subTest(paths=paths), patch("subprocess.run") as call:
                with self.assertRaisesRegex(FollowSymlinkError, message):
                    follow_symlinks(paths)
                call.assert_not_called()

    def test_typed_call_and_error_reporting(self):
        with patch("subprocess.run") as call:
            follow_symlinks([self.link])
            args = call.call_args.args[0]
            self.assertEqual(args, [
                "gdbus", "call", "--session", "--dest", "org.freedesktop.FileManager1",
                "--object-path", "/org/freedesktop/FileManager1", "--method",
                "org.freedesktop.FileManager1.ShowItems", "--timeout", "15",
                f"@as ['{self.target.as_uri()}']", "@s ''",
            ])
            self.assertTrue(call.call_args.kwargs["check"])
        for failure, message in (
            (FileNotFoundError(), "Required executable unavailable"),
            (subprocess.TimeoutExpired("gdbus", 20), "timed out"),
            (subprocess.CalledProcessError(1, "gdbus", stderr="service unavailable"),
             "service unavailable"),
        ):
            with (
                self.subTest(failure=failure),
                patch("subprocess.run", side_effect=failure),
                self.assertRaisesRegex(FollowSymlinkError, message),
            ):
                follow_symlinks([self.link])

    def test_real_glib_parses_the_exact_uri_array(self):
        library = os.environ.get("FM_ACTION_KIT_TEST_GLIB") or ctypes.util.find_library("glib-2.0")
        if not library:
            self.skipTest("GLib not available")
        glib = ctypes.CDLL(library)
        glib.g_variant_parse.argtypes = [ctypes.c_void_p, ctypes.c_char_p,
                                         ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p]
        glib.g_variant_parse.restype = ctypes.c_void_p
        glib.g_variant_get_type_string.argtypes = [ctypes.c_void_p]
        glib.g_variant_get_type_string.restype = ctypes.c_char_p
        glib.g_variant_get_child_value.argtypes = [ctypes.c_void_p, ctypes.c_size_t]
        glib.g_variant_get_child_value.restype = ctypes.c_void_p
        glib.g_variant_get_string.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
        glib.g_variant_get_string.restype = ctypes.c_char_p
        glib.g_variant_unref.argtypes = [ctypes.c_void_p]
        with patch("subprocess.run") as call:
            follow_symlinks([self.link])
            argv = call.call_args.args[0]
        variant = glib.g_variant_parse(None, argv[-2].encode(), None, None, None)
        self.assertTrue(variant)
        try:
            self.assertEqual(glib.g_variant_get_type_string(variant), b"as")
            child = glib.g_variant_get_child_value(variant, 0)
            try:
                self.assertEqual(glib.g_variant_get_string(child, None).decode(), self.target.as_uri())
            finally:
                glib.g_variant_unref(child)
        finally:
            glib.g_variant_unref(variant)

    def test_cli_requires_paths_and_handles_leading_hyphen(self):
        old = Path.cwd()
        os.chdir(self.root)
        self.addCleanup(os.chdir, old)
        link = self.root / "-link"
        link.symlink_to(self.target)
        with patch("subprocess.run") as call, redirect_stderr(io.StringIO()):
            self.assertEqual(main(["run-helper", "follow-symlink", "--", "-link"]), 0)
            call.assert_called_once()
            self.assertEqual(main(["run-helper", "follow-symlink", "--", "not-present"]), 1)
            call.assert_called_once()
            with self.assertRaises(SystemExit) as exc:
                main(["run-helper", "follow-symlink"])
            self.assertEqual(exc.exception.code, 2)

    def test_private_dbus_session_roundtrip(self):
        # The fixture runs using system PyGObject, not the project's Python.
        # A private bus guarantees no calls reach the user's desktop.
        gio_python = os.environ.get("FM_ACTION_KIT_TEST_GIO_PYTHON", "/usr/bin/python3")
        if not (shutil.which("dbus-run-session") and shutil.which("gdbus")
                and Path(gio_python).is_file()):
            if "FM_ACTION_KIT_TEST_GIO_PYTHON" in os.environ:
                self.fail("Required private D-Bus integration dependencies not available")
            self.skipTest("Private D-Bus integration dependencies not available")
        probe = subprocess.run(
            [gio_python, "-c", "from gi.repository import Gio, GLib"],
            capture_output=True, check=False,
        )
        if probe.returncode:
            if "FM_ACTION_KIT_TEST_GIO_PYTHON" in os.environ:
                self.fail(probe.stderr.decode())
            self.skipTest("PyGObject not available in system Python")
        bus_probe = subprocess.run(
            ["dbus-run-session", "--", "true"], capture_output=True, check=False,
        )
        if bus_probe.returncode and "FM_ACTION_KIT_TEST_GIO_PYTHON" not in os.environ:
            self.skipTest("Private D-Bus sessions are restricted in this environment")
        self.assertEqual(bus_probe.returncode, 0, bus_probe.stderr)
        second = self.root / "directory with spaces"
        second.mkdir()
        link2 = self.root / "second"
        link2.symlink_to(second)
        fixture = Path(__file__).with_name("fixtures") / "filemanager1_service.py"
        env = {**os.environ, "PYTHONPATH": str(Path(__file__).resolve().parents[1] / "src")}
        result = subprocess.run(
            ["dbus-run-session", "--", gio_python, str(fixture), sys.executable,
             str(self.link), str(link2), str(self.link)],
            check=False, capture_output=True, text=True, timeout=30, env=env,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(json.loads(result.stdout), [
            [self.target.as_uri(), second.as_uri()], "",
        ])


class IntegrationContractTests(unittest.TestCase):
    def test_registry_signature_and_dependencies(self):
        action = load_catalog().get("follow-symlink")
        self.assertEqual(execution_dependencies(action), ("fm-action-kit", "gdbus"))
        self.assertEqual(compile_helper(action).args, (
            "run-helper", "follow-symlink", "--", RefArgument(Reference.TARGET_PATHS),
        ))
        self.assertIn("--selection-parent-cwd",
                      compile_helper(action, selection_parent_cwd=True).args)
        for invalid in (
            replace(action, run=replace(action.run, args=(RefArgument(Reference.SELECTION_PATH),))),
            replace(action, match=(replace(action.match[0], kind=Kind.ANY),)),
        ):
            with self.assertRaises(HelperDefinitionError):
                compile_helper(invalid)
            self.assertEqual(ThunarBackend().generate([invalid]).artifacts, ())
            self.assertEqual(PcmanfmQtBackend().generate([invalid]).artifacts, ())

    def test_pcmanfm_qt_can_safely_support_custom_multi_link_action(self):
        action = load_catalog().get("follow-symlink")
        single = replace(action, match=(replace(action.match[0], contexts=(Context.SELECTION,)),))
        self.assertEqual(PcmanfmQtBackend().generate([single]).artifacts, ())
        multi = replace(single, match=(replace(single.match[0], count=SelectionCount(2, None)),))
        result = PcmanfmQtBackend().generate([multi])
        self.assertEqual(result.generated_action_ids, (action.id,))
        self.assertIs(result.assessments[0].compatibility, Compatibility.RUNTIME_VALIDATION)
        self.assertIn("SelectionCount=>1", result.artifacts[0].content)
        self.assertIn("TryExec=gdbus", result.artifacts[0].content)
        self.assertIn("ShowIfTrue=set -- %F", result.artifacts[0].content)


if __name__ == "__main__":
    unittest.main()
