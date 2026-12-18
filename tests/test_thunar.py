"""Thunar UCA source-derived matching, real libxfce4util expansion and shell tests."""

import ctypes
import ctypes.util
import io
import itertools
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from dataclasses import replace
from pathlib import Path
from xml.etree import ElementTree as ET

import yaml

from fm_action_kit.backends import Compatibility, DiagnosticCode
from fm_action_kit.backends.thunar import ThunarBackend
from fm_action_kit.cli import main
from fm_action_kit.loader import load_action, load_catalog
from fm_action_kit.model import Context

_XML_LANG = "{http://www.w3.org/XML/1998/namespace}lang"
_FILE_TYPES = {"audio-files", "image-files", "other-files", "text-files", "video-files"}


def action_with(match=None, argv=None, **kwargs):
    return load_action(yaml.safe_dump({
        "schema_version": 1, "id": "example", "name": {"en": "Example"},
        "match": match or [{"kind": "files", "count": {"min": 1}}],
        "run": {"argv": argv if argv is not None else ["example"]},
        **kwargs,
    }))


def entries(*actions):
    result = ThunarBackend().generate(actions)
    if not result.artifacts:
        raise AssertionError(result.assessments)
    return ET.fromstring(result.artifacts[0].content).findall("action")


def entry_types(entry):
    return {e.tag for e in entry if e.tag == "directories" or e.tag.endswith("-files")}


def matches(entry, types):
    """Oracle for 4.20.6 type/count checks and multiple-selection detection."""
    lo, hi = map(int, entry.findtext("range").split("-"))
    plural = any(code in entry.findtext("command") for code in ("%F", "%D", "%N", "%U"))
    return lo <= len(types) <= hi and (plural or len(types) == 1) and all(
        kind in entry_types(entry) for kind in types
    )


class ThunarXmlTests(unittest.TestCase):
    def test_whole_catalog_is_single_deterministic_artifact(self):
        catalog = load_catalog().actions
        backend = ThunarBackend()
        result = backend.generate(catalog)
        self.assertEqual(result, backend.generate(reversed(catalog)))
        self.assertEqual(result.skipped_action_ids, ())
        self.assertEqual(len(result.generated_action_ids), 14)
        self.assertEqual(len(result.artifacts), 1)
        self.assertEqual(result.artifacts[0].path, "uca.xml")
        root = ET.fromstring(result.artifacts[0].content)
        self.assertEqual(root.tag, "actions")
        ids = [e.findtext("unique-id") for e in root]
        self.assertEqual(len(ids), 15)
        self.assertEqual(len(set(ids)), 15)
        self.assertTrue(all(a.compatibility is Compatibility.RUNTIME_VALIDATION
                            for a in result.assessments if a.action_id in result.generated_action_ids))
        self.assertFalse(any(d.code is DiagnosticCode.RUNTIME_GENERATION_DEFERRED
                             for a in result.assessments for d in a.diagnostics))

    def test_append_images_filter_and_command(self):
        for direction in ("vertical", "horizontal"):
            entry, = entries(load_catalog().get(f"append-images-{direction}"))
            self.assertEqual(entry_types(entry), {"image-files"})
            self.assertEqual(entry.findtext("range"), "2-128")
            self.assertIn(f"append-images --direction {direction} --order natural -- %F",
                          entry.findtext("command"))
            self.assertTrue(matches(entry, ["image-files", "image-files"]))
            self.assertFalse(matches(entry, ["image-files"]))
            self.assertFalse(matches(entry, ["image-files", "text-files"]))

    def test_meld_homogeneous_two_or_three_items_only(self):
        actions = entries(load_catalog().get("meld"))
        self.assertEqual([e.findtext("unique-id") for e in actions],
                         ["fm-action-kit-meld--1", "fm-action-kit-meld--2"])
        self.assertEqual([entry_types(e) for e in actions], [_FILE_TYPES, {"directories"}])
        for count in range(1, 5):
            for types in itertools.product(("text-files", "image-files", "directories"), repeat=count):
                expected = 2 <= count <= 3 and (
                    all(t == "directories" for t in types)
                    or all(t != "directories" for t in types)
                )
                self.assertEqual(sum(matches(e, types) for e in actions), int(expected))

    def test_all_count_shapes_and_singular_command(self):
        for count, expected in (
            (1, "1-1"), (3, "3-3"), ({"min": 1}, "1-2147483647"),
            ({"min": 2}, "2-2147483647"), ({"max": 4}, "1-4"),
            ({"min": 2, "max": 4}, "2-4"),
        ):
            with self.subTest(count=count):
                entry, = entries(action_with([{"kind": "files", "count": count}]))
                self.assertEqual(entry.findtext("range"), expected)
                self.assertIn("%U", entry.findtext("command"))
                lo, hi = map(int, expected.split("-"))
                for n in range(1, 6):
                    self.assertEqual(matches(entry, ["other-files"] * n), lo <= n <= hi)

    def test_disjoint_count_alternatives(self):
        action = action_with([
            {"kind": "files", "count": 1}, {"kind": "any", "count": 2},
        ])
        self.assertEqual(len(entries(action)), 2)

    def test_emacs_accepts_mixed_selection_and_background(self):
        for name in ("open-in-emacs", "open-in-emacsclient"):
            entry, = entries(load_catalog().get(name))
            self.assertEqual(entry_types(entry), _FILE_TYPES | {"directories"})
            for types in (["directories"], ["text-files"], ["directories", "text-files"]):
                self.assertTrue(matches(entry, types))
            self.assertIn("%F", entry.findtext("command"))
        entry, = entries(load_catalog().get("open-in-emacsclient"))
        self.assertIn("exec emacsclient --no-wait --create-frame --alternate-editor= %F",
                      entry.findtext("command"))

    def test_xml_escapes_metadata_and_preserves_translations(self):
        action = action_with(
            name={"en": "A & B < C", "pt_BR": "Ação", "fr": "Fichier"},
            description={"en": 'Description "with" & <xml>', "pt_BR": "Descrição"},
            icon="/tmp/a & b.svg",
            match=[{"kind": "files", "count": 1, "patterns": ["*.txt", "a?&<"]}],
        )
        entry, = entries(action)
        self.assertEqual([(e.get(_XML_LANG), e.text) for e in entry.findall("name")],
                         [(None, "A & B < C"), ("fr", "Fichier"), ("pt_BR", "Ação")])
        self.assertEqual(entry.findtext("description"), 'Description "with" & <xml>')
        self.assertEqual(entry.findall("description")[1].get(_XML_LANG), "pt_BR")
        self.assertEqual(entry.findtext("icon"), "/tmp/a & b.svg")
        self.assertEqual(entry.findtext("patterns"), "*.txt;a?&<")

    def test_unrepresentable_predicates_are_not_weakened(self):
        for match in (
            [{"kind": "directories", "count": 1}],
            [{"kind": "directories", "count": 1, "contexts": ["background"]}],
            [{"kind": "symlinks", "count": 1}],
            [{"kind": "files", "count": 1, "mime_types": ["text/plain"]}],
            [{"kind": "files", "count": 1, "mime_types": ["audio/*"]}],
            [{"kind": "files", "count": 1, "schemes": ["file", "sftp"]}],
            [{"kind": "files", "count": 2**31}],
            [{"kind": "files", "count": 1}, {"kind": "files", "count": {"min": 1}}],
            *([{"kind": "files", "count": 1, "patterns": [p]}]
              for p in ("a;b", " a", "a ", "[ab]*", "!a")),
        ):
            with self.subTest(match=match):
                result = ThunarBackend().generate([action_with(match)])
                self.assertEqual(result.artifacts, ())
                self.assertEqual(result.skipped_action_ids, ("example",))
                self.assertIs(result.assessments[0].compatibility, Compatibility.UNSUPPORTED)
        result = ThunarBackend().generate([action_with(argv=["-example"])])
        self.assertEqual(result.skipped_action_ids, ("example",))


class ThunarShellTests(unittest.TestCase):
    """Execute harmless fixture commands after the same two-pass field expansion."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)
        self.bin = self.root / "bin with spaces"
        self.bin.mkdir()
        self.program = self.bin / "record"
        self.program.write_text("#!/bin/sh\nprintf '%s\\0' \"$@\"\n")
        self.program.chmod(0o755)
        self.paths = [self.root / "a 'quoted' %f & $HOME; `false`",
                      self.root / "ação\\path\n$(false) %D.txt"]
        self.uris = [p.as_uri() for p in self.paths]

    def expand(self, command, paths, uris):
        # Only nondeprecated codes are generated; the first Thunar pass copies
        # them (and %%) unchanged. The Xfce pass quotes every substituted word.
        values = {"f": list(map(str, paths[:1])), "F": list(map(str, paths)),
                  "u": uris[:1], "U": uris}
        return re.sub(r"%([%fFuU])",
                      lambda m: "%" if m[1] == "%" else
                      " ".join(shlex.quote(v) for v in values[m[1]]), command)

    def run_action(self, action, *, paths=None, uris=None, path=None, cwd=None):
        entry, = entries(action)
        command = self.expand(entry.findtext("command"),
                              self.paths if paths is None else paths,
                              self.uris if uris is None else uris)
        return subprocess.run(
            ["/bin/sh", "-c", command], cwd=cwd or self.root, capture_output=True,
            env={**os.environ, "PATH": str(self.bin) if path is None else path},
            check=False,
        )

    def assert_args(self, result, expected):
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout.split(b"\0")[:-1], [os.fsencode(a) for a in expected])

    def test_shell_quoting_argument_boundaries_and_literal_macros(self):
        args = ["", "a & <b> 'c' \"d\"", "$HOME", "$(false)", "100% %f %F %D %%", "a\\b"]
        prefix = "arg'= 100% "
        action = action_with(argv=[
            str(self.program), *args, {"ref": "selection.path", "prefix": prefix},
            {"ref": "selection.paths"}, {"ref": "selection.uri"}, {"ref": "selection.uris"},
        ])
        self.assert_args(self.run_action(action), [
            *args, prefix + str(self.paths[0]), *map(str, self.paths), self.uris[0], *self.uris,
        ])

    def test_scheme_guard_rejects_missing_uri_expansion(self):
        action = action_with(argv=[str(self.program), "do not execute"])
        result = self.run_action(action, paths=[], uris=[])
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stdout, b"")
        self.assertIn(b"no effective URIs supplied", result.stderr)

    def test_scheme_guard_rejects_any_non_file_uri(self):
        action = action_with(argv=[str(self.program), {"ref": "selection.paths"}])
        result = self.run_action(action, uris=[self.uris[0], "sftp://host/folder/test"])
        self.assertEqual(result.returncode, 1)
        self.assertEqual(result.stdout, b"")
        self.assertIn(b"non-file URI refused", result.stderr)

    def test_dependencies_are_required_including_additional_executables(self):
        action = action_with(argv=["record", "ok"], requires={"executables": ["missing"]})
        failure = self.run_action(action)
        self.assertEqual(failure.returncode, 127)
        self.assertIn(b"missing", failure.stderr)
        self.assertEqual(failure.stdout, b"")
        dependency = self.bin / "missing"
        dependency.mkdir()
        self.assertEqual(self.run_action(action).returncode, 127)
        dependency.rmdir()
        dependency.write_text("#!/bin/sh\nexit 0\n")
        self.assertEqual(self.run_action(action).returncode, 127)
        dependency.chmod(0o755)
        self.assert_args(self.run_action(action), ["ok"])
        self.assertEqual(self.run_action(action, path="/nonexistent").returncode, 127)

    def test_builtin_does_not_satisfy_executable_dependency(self):
        action = action_with(argv=["record", "ok"], requires={"executables": ["printf"]})
        result = self.run_action(action)
        self.assertEqual(result.returncode, 127)
        self.assertIn(b"printf", result.stderr)
        self.assertEqual(result.stdout, b"")

    def test_executable_path_is_quoted_and_percent_escaped(self):
        program = self.bin / "record 'quoted' %D"
        self.program.rename(program)
        action = action_with(argv=[str(program), "ok"])
        self.assert_args(self.run_action(action), ["ok"])

    def test_path_search_uses_empty_and_multiple_components(self):
        action = action_with(argv=["record", "ok"])
        self.assert_args(self.run_action(action, path=f"/nonexistent:{self.bin}:"), ["ok"])
        (self.root / "record").symlink_to(self.program)
        self.assert_args(self.run_action(action, path=":/nonexistent"), ["ok"])

    def test_missing_absolute_executable(self):
        action = action_with(argv=[str(self.root / "missing ' file")])
        result = self.run_action(action)
        self.assertEqual(result.returncode, 127)
        self.assertIn(b"required executable unavailable", result.stderr)

    def install_dispatcher(self):
        cli = self.bin / "fm-action-kit"
        module_path = Path(__file__).resolve().parents[1] / "src"
        cli.write_text(
            "#!/bin/sh\n"
            f"export PYTHONPATH={shlex.quote(str(module_path))}\n"
            f"exec {shlex.quote(sys.executable)} -m fm_action_kit \"$@\"\n"
        )
        cli.chmod(0o755)

    def test_duplicate_actual_dispatch_and_background_refusal(self):
        self.install_dispatcher()
        action = load_catalog().get("duplicate")
        source = self.root / "folder '%%f'"
        source.mkdir()
        (source / "sample.txt").write_text("fixture")
        background = self.run_action(action, paths=[source], uris=[source.as_uri()], cwd=source)
        self.assertEqual(background.returncode, 1, background.stderr)
        self.assertIn(b"background or ambiguous invocation", background.stderr)
        self.assertEqual(list(self.root.glob(source.name + ".*")), [])
        selected = self.run_action(action, paths=[source], uris=[source.as_uri()])
        self.assertEqual(selected.returncode, 0, selected.stderr)
        candidate = Path(os.fsdecode(selected.stdout).rstrip("\n"))
        self.assertEqual(candidate.parent, self.root)
        self.assertRegex(candidate.name, re.escape(source.name) + r"\.\d{4}-\d{2}-\d{2}\.\d{2}:\d{2}:\d{2}$")
        self.assertEqual((candidate / "sample.txt").read_text(), "fixture")
        link = self.root / "parent-alias"
        link.symlink_to(".", target_is_directory=True)
        alias = self.run_action(action, paths=[link], uris=[link.as_uri()])
        self.assertEqual(alias.returncode, 1)
        self.assertIn(b"ambiguous invocation", alias.stderr)
        self.assertEqual(list(self.root.glob("parent-alias.*")), [])
        dangling = self.root / "dangling"
        dangling.symlink_to("not-present")
        copied = self.run_action(action, paths=[dangling], uris=[dangling.as_uri()])
        self.assertEqual(copied.returncode, 0, copied.stderr)
        dangling_copy = Path(os.fsdecode(copied.stdout).rstrip("\n"))
        self.assertEqual(dangling_copy.parent, self.root)
        self.assertRegex(dangling_copy.name, r"^dangling\.\d{4}-\d{2}-\d{2}\.\d{2}:\d{2}:\d{2}$")
        self.assertEqual(os.readlink(dangling_copy), "not-present")
        # Bypassing the native exact-one count must not drop extra paths.
        before = set(self.root.iterdir())
        multiple = self.run_action(
            action, paths=[source, candidate], uris=[source.as_uri(), candidate.as_uri()]
        )
        self.assertEqual(multiple.returncode, 2)
        self.assertEqual(set(self.root.iterdir()), before)
        remote = self.run_action(action, paths=[source], uris=["sftp://example/folder"])
        self.assertEqual(remote.returncode, 1)
        self.assertIn(b"non-file URI refused", remote.stderr)
        self.assertEqual(set(self.root.iterdir()), before)

    def test_append_images_actual_dispatch_and_guards(self):
        executable = shutil.which("magick")
        if executable is None:
            self.skipTest("ImageMagick unavailable")
        self.install_dispatcher()
        (self.bin / "magick").symlink_to(executable)
        action = load_catalog().get("append-images-horizontal")
        for path, color in zip(self.paths, ("red", "blue"), strict=True):
            path.write_bytes(subprocess.check_output([
                executable, "-size", "2x1", f"xc:{color}", "PNG:-",
            ]))
        result = self.run_action(action)
        self.assertEqual(result.returncode, 0, result.stderr)
        candidate = Path(os.fsdecode(result.stdout).rstrip("\n"))
        self.assertEqual(candidate.parent, self.root)
        self.assertEqual(subprocess.check_output(
            [executable, "identify", "-format", "%wx%h", "-"], input=candidate.read_bytes(),
        ), b"4x1")
        previous = set(self.root.iterdir())
        remote = self.run_action(action, uris=[self.uris[0], "sftp://host/image.png"])
        self.assertEqual(remote.returncode, 1)
        self.assertIn(b"non-file URI refused", remote.stderr)
        self.assertEqual(set(self.root.iterdir()), previous)
        (self.bin / "magick").unlink()
        missing = self.run_action(action)
        self.assertEqual(missing.returncode, 127)
        self.assertIn(b"magick", missing.stderr)
        self.assertEqual(set(self.root.iterdir()), previous)

    def test_follow_symlink_actual_dispatch_and_guards(self):
        self.install_dispatcher()
        gdbus = self.bin / "gdbus"
        calls = self.root / "dbus-calls"
        gdbus.write_text(f"#!/bin/sh\nprintf '%s\\0' \"$@\" >> {shlex.quote(str(calls))}\n")
        gdbus.chmod(0o755)
        action = load_catalog().get("follow-symlink")
        first, second = self.paths
        target = self.root / "target ' %F, á"
        target.touch()
        directory = self.root / "directory"
        directory.mkdir()
        first.symlink_to(target)
        second.symlink_to(directory)
        result = self.run_action(action)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(f"@as ['{target.as_uri()}', '{directory.as_uri()}']".encode(),
                      calls.read_bytes().split(b"\0"))
        calls.unlink()
        for paths, cwd, message in (
            ([first, target], self.root, b"Not a symbolic link"),
            ([directory], directory, b"Not a symbolic link"),
        ):
            with self.subTest(paths=paths, cwd=cwd):
                refused = self.run_action(action, paths=paths, uris=[p.as_uri() for p in paths],
                                          cwd=cwd)
                self.assertEqual(refused.returncode, 1, refused.stderr)
                self.assertIn(message, refused.stderr)
            self.assertEqual(refused.stdout, b"")
            self.assertFalse(calls.exists())
        # The bundled action explicitly allows a directory-link background.
        background = self.run_action(action, paths=[second], uris=[second.as_uri()], cwd=second)
        self.assertEqual(background.returncode, 0, background.stderr)
        # A custom selection-only version must still reject that context.
        strict = replace(action, match=(replace(action.match[0], contexts=(Context.SELECTION,)),))
        refused = self.run_action(strict, paths=[second], uris=[second.as_uri()], cwd=second)
        self.assertEqual(refused.returncode, 1, refused.stderr)
        self.assertIn(b"ambiguous invocation", refused.stderr)
        parent_alias = self.root / "parent-alias"
        parent_alias.symlink_to(".")
        refused = self.run_action(strict, paths=[parent_alias], uris=[parent_alias.as_uri()])
        self.assertEqual(refused.returncode, 1, refused.stderr)
        self.assertIn(b"ambiguous invocation", refused.stderr)
        self.assertEqual(refused.stdout, b"")
        self.assertEqual(self.run_action(strict, paths=[parent_alias, first],
                                         uris=[parent_alias.as_uri(), first.as_uri()]).returncode, 0)
        remote = self.run_action(action, uris=[self.uris[0], "sftp://host/alias"])
        self.assertEqual(remote.returncode, 1)
        self.assertIn(b"non-file URI refused", remote.stderr)
        gdbus.unlink()
        missing = self.run_action(action)
        self.assertEqual(missing.returncode, 127)
        self.assertIn(b"gdbus", missing.stderr)

    def test_target_paths_and_prefixed_target_directory(self):
        match = [{"kind": "any", "count": {"min": 1}, "contexts": ["background", "selection"]}]
        action = action_with(match, [str(self.program), {"ref": "target.paths"}])
        self.assert_args(self.run_action(action), list(map(str, self.paths)))
        self.assert_args(self.run_action(action, paths=[self.root], uris=[self.root.as_uri()]),
                         [str(self.root)])
        match = [{"kind": "directories", "count": 1, "contexts": ["selection", "background"]}]
        action = action_with(match, [str(self.program), {"ref": "target.directory",
                                                        "prefix": "--workdir="}])
        self.assert_args(self.run_action(action, paths=[self.root], uris=[self.root.as_uri()]),
                         ["--workdir=" + str(self.root)])


class RealXfceExpansionTests(ThunarShellTests):
    """Run the same shell tests using actual libxfce4util field-code expansion."""

    @classmethod
    def setUpClass(cls):
        glib = os.environ.get("FM_ACTION_KIT_TEST_GLIB") or ctypes.util.find_library("glib-2.0")
        xfce = os.environ.get("FM_ACTION_KIT_TEST_XFCEUTIL") or ctypes.util.find_library("xfce4util")
        if not glib or not xfce:
            raise unittest.SkipTest("GLib and libxfce4util not available")
        cls.g = ctypes.CDLL(glib)
        cls.x = ctypes.CDLL(xfce)
        cls.g.g_slist_append.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
        cls.g.g_slist_append.restype = ctypes.c_void_p
        cls.g.g_slist_free.argtypes = [ctypes.c_void_p]
        cls.g.g_free.argtypes = [ctypes.c_void_p]
        cls.x.xfce_expand_desktop_entry_field_codes.argtypes = [
            ctypes.c_char_p, ctypes.c_void_p, ctypes.c_char_p, ctypes.c_char_p,
            ctypes.c_char_p, ctypes.c_int,
        ]
        cls.x.xfce_expand_desktop_entry_field_codes.restype = ctypes.c_void_p

    def expand(self, command, paths, uris):
        # Thunar's deprecated-code pass is an identity on all generated codes.
        self.assertFalse(any(m[1] in "dDnN" for m in re.finditer(r"%(.)", command)))
        buffers = [ctypes.create_string_buffer(uri.encode()) for uri in uris]
        items = None
        for buffer in buffers:
            items = self.g.g_slist_append(items, ctypes.cast(buffer, ctypes.c_void_p))
        try:
            result = self.x.xfce_expand_desktop_entry_field_codes(
                command.encode(), items, None, None, None, 0
            )
            self.assertTrue(result)
            try:
                return ctypes.string_at(result)
            finally:
                self.g.g_free(result)
        finally:
            self.g.g_slist_free(items)


class ThunarCliTests(unittest.TestCase):
    @staticmethod
    def invoke(output, *args):
        stdout, stderr = io.StringIO(), io.StringIO()
        with redirect_stderr(stderr), redirect_stdout(stdout):
            code = main(["generate", "--backend", "thunar", "--output", str(output), *args])
        return code, stdout.getvalue(), stderr.getvalue()

    def test_aggregate_output_and_no_overwrite(self):
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "generated"
            code, stdout, stderr = self.invoke(output)
            self.assertEqual(code, 0)
            self.assertIn("Generated 1 file(s)", stdout)
            self.assertIn("Included 14 action(s)", stdout)
            self.assertNotIn("Skipped:", stderr)
            original = (output / "uca.xml").read_bytes()
            self.assertEqual(len(ET.fromstring(original)), 15)
            code, _, stderr = self.invoke(output, "--action", "meld")
            self.assertEqual(code, 1)
            self.assertIn("Refusing to overwrite", stderr)
            self.assertEqual((output / "uca.xml").read_bytes(), original)

    def test_strict_runtime_guarded_actions_succeed(self):
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "editors"
            code, _, stderr = self.invoke(
                output, "--strict", "--action", "open-in-emacs", "--action", "open-in-emacsclient"
            )
            self.assertEqual(code, 0, stderr)
            self.assertEqual(len(ET.parse(output / "uca.xml").getroot()), 2)
            output = Path(tmp) / "all"
            code, _, stderr = self.invoke(output, "--strict")
            self.assertEqual(code, 0, stderr)
            self.assertEqual(len(ET.parse(output / "uca.xml").getroot()), 15)


if __name__ == "__main__":
    unittest.main()
