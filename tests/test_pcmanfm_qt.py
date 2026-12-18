"""Source-derived PCManFM-Qt behavior and native syntax tests."""

import configparser
import ctypes
import ctypes.util
import io
import itertools
import os
import re
import subprocess
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

import yaml

from fm_action_kit.backends import Compatibility, DiagnosticCode
from fm_action_kit.backends.desema import escape_value, serialize_value
from fm_action_kit.backends.pcmanfm_qt import PcmanfmQtBackend
from fm_action_kit.cli import main
from fm_action_kit.loader import load_action, load_catalog


def action_with(match, argv=None, **kwargs):
    raw = {
        "schema_version": 1, "id": "example", "name": {"en": "Example"},
        "match": match,
        "run": {"argv": argv if argv is not None else ["example"]},
        **kwargs,
    }
    return load_action(yaml.safe_dump(raw))


def read_entry(content):
    parser = configparser.ConfigParser(interpolation=None, delimiters=("=",))
    parser.optionxform = str
    parser.read_string(content)
    return parser


def profiles(entry):
    return [entry[f"X-Action-Profile {name}"]
            for name in entry["Desktop Entry"]["Profiles"].split(";") if name]


def render(action):
    result = PcmanfmQtBackend().generate([action])
    if not result.artifacts:
        raise AssertionError(result.assessments)
    return read_entry(result.artifacts[0].content)


def matches_count(section, count):
    rule = section.get("SelectionCount", ">0")
    op, value = rule[0], int(rule[1:])
    return {"=": count == value, "<": count < value, ">": count > value}[op]


def matches_kind(section, items):
    """Independent oracle for the pseudo-MIME rules emitted for object kinds."""
    rules = section.get("MimeTypes", "all/all;").split(";")
    positive = [r for r in rules if r and not r.startswith("!")]
    negative = [r[1:] for r in rules if r.startswith("!")]

    def applies(rule):
        if rule == "all/all":
            return [True for _ in items]
        if rule == "all/allfiles":
            return [not d for d in items]
        raise AssertionError(rule)

    return any(all(applies(rule)) for rule in positive) and not any(
        any(applies(rule)) for rule in negative
    )


def matches_entry(entry, items):
    root = entry["Desktop Entry"]
    if not matches_count(root, len(items)) or not matches_kind(root, items):
        return False
    return any(matches_count(p, len(items)) and matches_kind(p, items)
               for p in profiles(entry))


class BackendOutputTests(unittest.TestCase):
    def test_bundled_catalog_generates_thirteen_actions(self):
        result = PcmanfmQtBackend().generate(load_catalog().actions)
        self.assertEqual(len(result.artifacts), 13)
        self.assertEqual(result.skipped_action_ids, ("duplicate",))
        for artifact in result.artifacts:
            with self.subTest(artifact=artifact.path):
                root = read_entry(artifact.content)["Desktop Entry"]
                self.assertEqual(root["Type"], "Action")
                self.assertEqual(root["TargetContext"], "true")
                self.assertEqual(root["Schemes"], "file;")
                self.assertIn("TryExec", root)
                self.assertIn("Name[pt_BR]", root)
                self.assertTrue(artifact.path.startswith("fm-action-kit-"))

    def test_append_images_mime_count_and_command(self):
        for direction in ("vertical", "horizontal"):
            entry = render(load_catalog().get(f"append-images-{direction}"))
            root = entry["Desktop Entry"]
            profile, = profiles(entry)
            self.assertEqual(root["MimeTypes"], "all/allfiles;")
            self.assertEqual(root["Schemes"], "file;")
            self.assertEqual(root["TargetLocation"], "false")
            self.assertEqual(root["TryExec"], "fm-action-kit")
            self.assertEqual(profile["TryExec"], "magick")
            self.assertEqual(profile["MimeTypes"], "image/*;")
            self.assertEqual(profile["Exec"], f"fm-action-kit run-helper append-images "
                                             f"--direction {direction} --order natural -- %F")
            for count in (1, 2, 128, 129):
                self.assertEqual(matches_count(root, count) and matches_count(profile, count),
                                 2 <= count <= 128)

    def test_meld_count_and_homogeneity(self):
        entry = render(load_catalog().get("meld"))
        root = entry["Desktop Entry"]
        self.assertEqual(root["SelectionCount"], ">1")
        self.assertEqual(root["Name[fr]"], "Comparer avec Meld")
        self.assertEqual(root["TryExec"], "meld")
        self.assertEqual(root["TargetLocation"], "false")
        self.assertEqual(len(profiles(entry)), 2)
        for profile in profiles(entry):
            self.assertEqual(profile["SelectionCount"], "<4")
            self.assertEqual(profile["Exec"], "meld %F")
        for count in range(1, 6):
            for items in itertools.product((False, True), repeat=count):
                expected = count in (2, 3) and (all(items) or not any(items))
                self.assertEqual(matches_entry(entry, items), expected, (count, items))

    def test_vscode_and_directory_target(self):
        code = render(load_catalog().get("vscode-diff"))
        self.assertEqual(profiles(code)[0]["Exec"], "code --diff %F")
        self.assertEqual(profiles(code)[0]["SelectionCount"], "=2")
        qterm = render(load_catalog().get("open-in-qterminal"))
        self.assertEqual(profiles(qterm)[0]["Exec"], "qterminal --workdir=%f")
        self.assertEqual(profiles(qterm)[0]["SelectionCount"], "=1")
        self.assertEqual(qterm["Desktop Entry"]["TargetLocation"], "true")
        self.assertTrue(matches_entry(qterm, [True]))
        self.assertFalse(matches_entry(qterm, [False]))

    def test_emacs_actions_match_any_nonempty_local_selection_or_background(self):
        catalog = load_catalog()
        cases = (
            ("open-in-emacs", "emacs", "emacs -- %F"),
            ("open-in-emacsclient", "emacsclient",
             "emacsclient --no-wait --create-frame --alternate-editor= %F"),
        )
        for action_id, executable, command in cases:
            with self.subTest(action_id=action_id):
                entry = render(catalog.get(action_id))
                root = entry["Desktop Entry"]
                self.assertEqual(root["TargetContext"], "true")
                self.assertEqual(root["TargetLocation"], "true")
                self.assertEqual(root["Schemes"], "file;")
                self.assertEqual(root["TryExec"], executable)
                profile, = profiles(entry)
                self.assertEqual(profile["MimeTypes"], "all/all;")
                self.assertEqual(profile["SelectionCount"], ">0")
                self.assertEqual(profile["Exec"], command)
                if executable == "emacsclient":
                    self.assertEqual(profile["TryExec"], "emacs")
                else:
                    self.assertNotIn("TryExec", profile)
                self.assertFalse(matches_entry(entry, []))
                for count in range(1, 6):
                    for items in itertools.product((False, True), repeat=count):
                        self.assertTrue(matches_entry(entry, items), items)
                # Folder background is represented by one effective directory.
                self.assertTrue(matches_entry(entry, [True]))

    def test_target_paths_does_not_weaken_context_restrictions(self):
        for contexts in (["selection"], ["background"]):
            with self.subTest(contexts=contexts):
                action = action_with([{"kind": "any", "count": {"min": 1},
                                       "contexts": contexts}],
                                     ["example", {"ref": "target.paths"}])
                result = PcmanfmQtBackend().generate([action])
                self.assertEqual(result.artifacts, ())
                self.assertIs(result.assessments[0].compatibility, Compatibility.UNSUPPORTED)
        action = action_with([{"kind": "files", "count": {"min": 1}}],
                             ["example", {"ref": "target.paths"}])
        self.assertEqual(profiles(render(action))[0]["Exec"], "example %F")

    def test_multiple_count_shapes_and_alternatives(self):
        action = action_with([
            {"kind": "files", "count": {"min": 2, "max": 4}},
            {"kind": "directories", "count": {"min": 5, "max": 6}},
            {"kind": "files", "count": {"min": 8}},
        ])
        entry = render(action)
        for count in range(1, 11):
            files = (False,) * count
            dirs = (True,) * count
            self.assertEqual(matches_entry(entry, files), 2 <= count <= 4 or count >= 8)
            self.assertEqual(matches_entry(entry, dirs), 5 <= count <= 6)

    def test_common_upper_bound(self):
        action = action_with([
            {"kind": "files", "count": {"min": 2, "max": 10_000}},
            {"kind": "directories", "count": {"min": 5, "max": 10_000}},
        ])
        entry = render(action)
        self.assertEqual(entry["Desktop Entry"]["SelectionCount"], "<10001")
        self.assertEqual(len(profiles(entry)), 2)
        self.assertTrue(matches_entry(entry, [True] * 5))
        self.assertFalse(matches_entry(entry, [True] * 4))

    def test_any_count_and_forced_single_invocation(self):
        action = action_with([{"kind": "files", "count": {"min": 1}}],
                             ["example", {"ref": "selection.path"}, {"ref": "selection.paths"}])
        self.assertEqual(profiles(render(action))[0]["Exec"], "example %O %f %F")
        action = action_with([{"kind": "files", "count": {"min": 1}}], ["example", "fixed"])
        self.assertEqual(profiles(render(action))[0]["Exec"], "example %O fixed")
        action = action_with([{"kind": "files", "count": 2}],
                             ["example", {"ref": "selection.paths"}, {"ref": "selection.path"}])
        self.assertEqual(profiles(render(action))[0]["Exec"], "example %F %f")

    def test_mime_files_kind_hoisted(self):
        action = action_with([{"kind": "files", "count": 1,
                               "mime_types": ["image/*", "text/plain"]}])
        entry = render(action)
        self.assertEqual(entry["Desktop Entry"]["MimeTypes"], "all/allfiles;")
        self.assertEqual(profiles(entry)[0]["MimeTypes"], "image/*;text/plain;")

    def test_glob_case_and_semicolon(self):
        action = action_with([{"kind": "files", "count": 1, "patterns": ["*;*.txt", "?.pdf"]}])
        profile = profiles(render(action))[0]
        self.assertEqual(profile["Matchcase"], "true")
        self.assertEqual(profile["Basenames"], r"*\;*.txt;?.pdf;")

    def test_dependencies_and_localization(self):
        action = action_with([{"kind": "files", "count": 1}], ["example"],
                             requires={"executables": ["example", "other"]},
                             name={"en": "100% ready", "pt_BR": "  Pronto%  "},
                             description={"en": "100% ready"})
        entry = render(action)
        self.assertEqual(entry["Desktop Entry"]["TryExec"], "example")
        self.assertEqual(profiles(entry)[0]["TryExec"], "other")
        self.assertEqual(entry["Desktop Entry"]["Name"], "100%% ready")
        self.assertEqual(entry["Desktop Entry"]["Tooltip"], "100% ready")
        self.assertEqual(entry["Desktop Entry"]["Name[pt_BR]"], r"\s\sPronto%%\s\s")

    def test_description_is_metadata_warning_not_failure(self):
        result = PcmanfmQtBackend().generate([load_catalog().get("meld")])
        self.assertEqual(result.assessments[0].compatibility, Compatibility.NATIVE)
        self.assertTrue(any(d.code is DiagnosticCode.PRESENTATION_UNAVAILABLE
                            for d in result.assessments[0].diagnostics))


class UnsupportedTests(unittest.TestCase):
    def test_unrepresentable_combinations(self):
        cases = [
            action_with([{"kind": "directories", "count": 1}]),
            action_with([{"kind": "directories", "count": 1, "contexts": ["background"]}]),
            action_with([{"kind": "symlinks", "count": 1}]),
            action_with([{"kind": "files", "count": 2, "mime_types": ["image/*", "text/plain"]}]),
            action_with([{"kind": "files", "count": 2, "patterns": ["*.png", "*.jpg"]}]),
            action_with([{"kind": "files", "count": 2, "schemes": ["file", "sftp"]}]),
            action_with([{"kind": "files", "count": 1, "patterns": ["[ab]*"]}]),
            action_with([{"kind": "files", "count": 1, "patterns": ["!*.txt"]}]),
            action_with([{"kind": "files", "count": 1, "mime_types": ["all/all"]}]),
            action_with([{"kind": "files", "count": 1, "mime_types": ["!image/png"]}]),
            action_with([{"kind": "files", "count": 1,
                          "mime_types": ["text/plain"]},
                         {"kind": "directories", "count": 2}]),
            action_with([{"kind": "files", "count": 1}], ["example", {"ref": "selection.uri"}]),
            action_with([{"kind": "files", "count": 2}], ["example", {"ref": "selection.uris"}]),
            action_with([{"kind": "files", "count": 1}], ["example", {"ref": "context.directory"}]),
            action_with([{"kind": "files", "count": 2**31}]),
            action_with([{"kind": "files", "count": {"min": 2, "max": 1000}},
                         {"kind": "directories", "count": {"min": 3, "max": 900}},
                         {"kind": "files", "count": {"min": 4}}]),
            action_with([{"kind": "files", "count": 1}],
                        requires={"executables": ["example", "two", "three"]}),
        ]
        backend = PcmanfmQtBackend()
        for action in cases:
            with self.subTest(action=action):
                result = backend.generate([action])
                self.assertIs(result.assessments[0].compatibility, Compatibility.UNSUPPORTED)
                self.assertEqual(result.artifacts, ())


class GlibTests(unittest.TestCase):
    """Check the real GKeyFile and GLib argv parser used by libfm-qt."""

    @classmethod
    def setUpClass(cls):
        library = os.environ.get("FM_ACTION_KIT_TEST_GLIB") or ctypes.util.find_library("glib-2.0")
        if library is None:
            raise unittest.SkipTest("GLib library unavailable")
        cls.g = ctypes.CDLL(library)
        signatures = {
            "g_key_file_new": (ctypes.c_void_p, []),
            "g_key_file_free": (None, [ctypes.c_void_p]),
            "g_key_file_load_from_data": (ctypes.c_int, [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_size_t,
                                                   ctypes.c_int, ctypes.c_void_p]),
            "g_key_file_get_string": (ctypes.c_void_p, [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_char_p, ctypes.c_void_p]),
            "g_key_file_get_string_list": (ctypes.POINTER(ctypes.c_char_p),
                                          [ctypes.c_void_p, ctypes.c_char_p, ctypes.c_char_p,
                                           ctypes.POINTER(ctypes.c_size_t), ctypes.c_void_p]),
            "g_shell_quote": (ctypes.c_void_p, [ctypes.c_char_p]),
            "g_shell_parse_argv": (ctypes.c_int, [ctypes.c_char_p, ctypes.POINTER(ctypes.c_int),
                                             ctypes.POINTER(ctypes.POINTER(ctypes.c_char_p)), ctypes.c_void_p]),
            "g_free": (None, [ctypes.c_void_p]),
            "g_strfreev": (None, [ctypes.POINTER(ctypes.c_char_p)]),
        }
        for name, (restype, argtypes) in signatures.items():
            function = getattr(cls.g, name)
            function.restype, function.argtypes = restype, argtypes

    def keyfile(self, content):
        data = content.encode()
        file = self.g.g_key_file_new()
        self.addCleanup(self.g.g_key_file_free, file)
        self.assertTrue(self.g.g_key_file_load_from_data(file, data, len(data), 0, None))
        return file

    def get_string(self, file, section, key):
        value = self.g.g_key_file_get_string(file, section.encode(), key.encode(), None)
        self.assertTrue(value)
        try:
            return ctypes.string_at(value).decode()
        finally:
            self.g.g_free(value)

    def quote(self, value):
        quoted = self.g.g_shell_quote(value.encode())
        try:
            return ctypes.string_at(quoted).decode()
        finally:
            self.g.g_free(quoted)

    def argv(self, command):
        argc = ctypes.c_int()
        argv = ctypes.POINTER(ctypes.c_char_p)()
        self.assertTrue(self.g.g_shell_parse_argv(command.encode(), ctypes.byref(argc), ctypes.byref(argv), None))
        try:
            return [argv[i].decode() for i in range(argc.value)]
        finally:
            self.g.g_strfreev(argv)

    def expanded(self, exec_line, paths):
        # Model the four field codes emitted by this adapter using GLib's
        # own shell quoting. The actual libfm-qt behavior was source-verified.
        substitutions = {
            "%%": "%", "%O": "", "%f": self.quote(paths[0]),
            "%F": " ".join(self.quote(path) for path in paths),
        }
        return re.sub(r"%[%OfF]", lambda m: substitutions[m.group()], exec_line)

    def get_exec(self, action):
        result = PcmanfmQtBackend().generate([action])
        self.assertTrue(result.artifacts)
        file = self.keyfile(result.artifacts[0].content)
        return self.get_string(file, "X-Action-Profile profile-1", "Exec")

    def test_follow_symlink_menu_guard_uses_real_shell_quoting(self):
        action = load_catalog().get("follow-symlink")
        result = PcmanfmQtBackend().generate([action])
        file = self.keyfile(result.artifacts[0].content)
        guard = self.get_string(file, "X-Action-Profile profile-1", "ShowIfTrue")
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            target = root / "target"
            target.mkdir()
            first = root / "link ' $(false) %F"
            first.symlink_to(target)
            second = root / "dangling á,\n%"
            second.symlink_to("absent")
            for paths, expected in (
                ([first], 0), ([first, second], 0), ([target], 1), ([first, target], 1),
            ):
                with self.subTest(paths=paths):
                    cmd = self.expanded(guard, list(map(str, paths)))
                    result = subprocess.run(["/bin/sh", "-c", cmd], check=False)
                    self.assertEqual(result.returncode, expected)

    def test_literal_value_and_string_list_round_trip(self):
        value = "  first \\ second\t\n\r ; "
        items = (" *.txt ", "a;b", "x\\y", "ação")
        file = self.keyfile(
            f"[Desktop Entry]\nName={escape_value(value)}\nBasenames={serialize_value(items)}\n"
        )
        self.assertEqual(self.get_string(file, "Desktop Entry", "Name"), value)
        length = ctypes.c_size_t()
        values = self.g.g_key_file_get_string_list(file, b"Desktop Entry", b"Basenames",
                                                  ctypes.byref(length), None)
        self.assertTrue(values)
        try:
            self.assertEqual(tuple(values[i].decode() for i in range(length.value)), items)
        finally:
            self.g.g_strfreev(values)

    def test_append_images_round_trip_arguments(self):
        paths = ["/tmp/ação 'quote' [0] %F.png", "/tmp/line\nbreak;$(touch nope).jpg"]
        for direction in ("vertical", "horizontal"):
            action = load_catalog().get(f"append-images-{direction}")
            self.assertEqual(self.argv(self.expanded(self.get_exec(action), paths)), [
                "fm-action-kit", "run-helper", "append-images", "--direction", direction,
                "--order", "natural", "--", *paths,
            ])

    def test_selected_paths_and_literal_field_codes(self):
        paths = ["/tmp/ação 'quote' 100% %f $HOME \\ a=b,c",
                 "/tmp/line\nbreak;$(touch nope)"]
        literals = ["", "100% %F %f %O", "a=b ; $HOME", "a' quote \\ and \"double\"", "# comment"]
        action = action_with([{"kind": "files", "count": 2}],
                             ["/tmp/my app", *literals, {"ref": "selection.paths"}])
        command = self.get_exec(action)
        self.assertEqual(self.argv(self.expanded(command, paths)),
                         ["/tmp/my app", *literals, *paths])

    def test_emacs_target_paths_round_trip_for_selection_and_background(self):
        catalog = load_catalog()
        cases = (
            ("open-in-emacs", ["emacs", "--"]),
            ("open-in-emacsclient",
             ["emacsclient", "--no-wait", "--create-frame", "--alternate-editor="]),
        )
        for action_id, fixed_args in cases:
            exec_line = self.get_exec(catalog.get(action_id))
            for paths in (
                ["/tmp/current directory 100%"],
                ["/tmp/ação 'file' %F.txt", "/tmp/directory with spaces",
                 "/tmp/-option", "/tmp/line\nbreak;$(touch nope)"],
            ):
                with self.subTest(action_id=action_id, paths=paths):
                    self.assertEqual(self.argv(self.expanded(exec_line, paths)),
                                     fixed_args + paths)

    def test_prefixed_reference_stays_one_argument(self):
        action = action_with([{"kind": "directories", "count": 1,
                               "contexts": ["selection", "background"]}],
                             ["qterminal", {"ref": "target.directory", "prefix": "--workdir="}])
        path = "/tmp/a b'c\\d%f"
        self.assertEqual(self.argv(self.expanded(self.get_exec(action), [path])),
                         ["qterminal", "--workdir=" + path])
        prefix = "arg 'quoted'= 100% "
        action = action_with([{"kind": "files", "count": 1}],
                             ["example", {"ref": "selection.path", "prefix": prefix}])
        self.assertEqual(self.argv(self.expanded(self.get_exec(action), [path])),
                         ["example", prefix + path])


class GenerateCliTests(unittest.TestCase):
    @staticmethod
    def invoke(output, *args):
        stdout, stderr = io.StringIO(), io.StringIO()
        with redirect_stdout(stdout), redirect_stderr(stderr):
            code = main(["generate", "--backend", "pcmanfm-qt", "--output", str(output), *args])
        return code, stdout.getvalue(), stderr.getvalue()

    def test_generate_catalog_and_refuse_overwrite(self):
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "generated"
            code, stdout, stderr = self.invoke(output)
            self.assertEqual(code, 0)
            self.assertIn("Generated 13 file(s)", stdout)
            self.assertIn("Skipped: duplicate", stderr)
            self.assertEqual(len(list(output.glob("*.desktop"))), 13)
            existing = output / "fm-action-kit-meld.desktop"
            before = existing.read_bytes()
            code, _, stderr = self.invoke(output, "--action", "meld")
            self.assertEqual(code, 1)
            self.assertIn("Refusing to overwrite", stderr)
            self.assertEqual(existing.read_bytes(), before)

    def test_generate_emacs_pair_strictly(self):
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp) / "editors"
            code, stdout, stderr = self.invoke(
                output, "--strict", "--action", "open-in-emacs", "--action", "open-in-emacsclient"
            )
            self.assertEqual(code, 0)
            self.assertIn("Generated 2 file(s)", stdout)
            self.assertNotIn("error:", stderr)
            self.assertEqual(sorted(p.name for p in output.glob("*.desktop")), [
                "fm-action-kit-open-in-emacs.desktop", "fm-action-kit-open-in-emacsclient.desktop",
            ])

    def test_strict_and_explicit_unsupported_produce_no_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            for args in (("--strict",), ("--action", "meld", "--action", "duplicate"),
                         ("--action", "unknown")):
                with self.subTest(args=args):
                    output = Path(tmp) / "generated"
                    self.assertEqual(self.invoke(output, *args)[0], 1)
                    self.assertFalse(output.exists())

    def test_exclusive_creation_preserves_existing_destinations(self):
        with tempfile.TemporaryDirectory() as tmp:
            output = Path(tmp)
            existing = output / "fm-action-kit-vscode-diff.desktop"
            existing.symlink_to(output / "missing")
            self.assertEqual(self.invoke(output, "--action", "meld", "--action", "vscode-diff")[0], 1)
            self.assertTrue(existing.is_symlink())
            self.assertFalse((output / "fm-action-kit-meld.desktop").exists())
            self.assertFalse((output / "missing").exists())

    def test_output_directory_symlink_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            dest = root / "actual"
            dest.mkdir()
            link = root / "link"
            link.symlink_to(dest, target_is_directory=True)
            self.assertEqual(self.invoke(link, "--action", "meld")[0], 1)
            self.assertEqual(list(dest.iterdir()), [])


if __name__ == "__main__":
    unittest.main()
