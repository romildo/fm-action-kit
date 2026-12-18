import copy
import io
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path

import yaml

from fm_action_kit.cli import main
from fm_action_kit.loader import CatalogError, load_action, load_catalog
from fm_action_kit.model import Command, Context, Helper, Kind, RefArgument, Reference
from fm_action_kit.validator import schema_validator


def definition():
    return {
        "schema_version": 1,
        "id": "demo",
        "name": {"en": "Example", "pt_BR": "Exemplo"},
        "match": [{"count": 1, "kind": "directories"}],
        "run": {"argv": ["emacs", {"ref": "selection.path"}]},
    }


def parse(raw):
    return load_action(yaml.safe_dump(raw), "test.yaml")


class ModelTests(unittest.TestCase):
    def test_schema_is_valid(self):
        self.assertIsNotNone(schema_validator())

    def test_defaults_and_implicit_dependency(self):
        action = parse(definition())
        self.assertEqual(action.executables, ("emacs",))
        self.assertEqual(action.match[0].schemes, ("file",))
        self.assertEqual(action.match[0].contexts, (Context.SELECTION,))
        self.assertTrue(action.match[0].count.exact_one)
        self.assertIsInstance(action.run, Command)
        self.assertEqual(action.run.args, (RefArgument(Reference.SELECTION_PATH),))

    def test_language_fallback(self):
        action = parse(definition())
        self.assertEqual(action.name.get("pt-BR.UTF-8"), "Exemplo")
        self.assertEqual(action.name.get("de_DE"), "Example")
        raw = definition()
        raw["name"]["pt"] = "Português"
        self.assertEqual(parse(raw).name.get("pt_PT"), "Português")

    def test_range_matching(self):
        raw = definition()
        raw["match"][0]["count"] = {"min": 2, "max": 3}
        count = parse(raw).match[0].count
        self.assertFalse(count.includes(1))
        self.assertTrue(count.includes(2))
        self.assertTrue(count.includes(3))
        self.assertFalse(count.includes(4))

    def test_unbounded_range(self):
        raw = definition()
        raw["match"][0]["count"] = {"min": 2}
        count = parse(raw).match[0].count
        self.assertIsNone(count.maximum)
        self.assertTrue(count.includes(500))

    def test_target_directory_argument(self):
        raw = definition()
        raw["match"][0]["contexts"] = ["selection", "background"]
        raw["run"]["argv"] = ["foot", {"ref": "target.directory", "prefix": "--working-directory="}]
        action = parse(raw)
        self.assertEqual(action.run.args, (RefArgument(Reference.TARGET_DIRECTORY,
                                                       "--working-directory="),))
        self.assertEqual(action.executables, ("foot",))

    def test_target_paths_accepts_all_contexts(self):
        for contexts in (["selection"], ["background"], ["selection", "background"]):
            with self.subTest(contexts=contexts):
                raw = definition()
                raw["match"][0].update(kind="any", count={"min": 1}, contexts=contexts)
                raw["run"]["argv"] = ["emacs", "--", {"ref": "target.paths"}]
                action = parse(raw)
                self.assertEqual(action.run.args[-1], RefArgument(Reference.TARGET_PATHS))
                self.assertTrue(action.run.args[-1].ref.plural)
                self.assertTrue(action.run.args[-1].ref.local)
                self.assertFalse(action.run.args[-1].ref.selection)

    def test_emacs_catalog_actions(self):
        catalog = load_catalog()
        for action_id, executable, expected_args in (
            ("open-in-emacs", "emacs", ("--",)),
            ("open-in-emacsclient", "emacsclient",
             ("--no-wait", "--create-frame", "--alternate-editor=")),
        ):
            with self.subTest(action_id=action_id):
                action = catalog.get(action_id)
                self.assertEqual(action.run.executable, executable)
                self.assertEqual(action.run.args, (*expected_args, RefArgument(Reference.TARGET_PATHS)))
                self.assertEqual(len(action.match), 1)
                clause = action.match[0]
                self.assertIs(clause.kind, Kind.ANY)
                self.assertEqual(clause.count.minimum, 1)
                self.assertIsNone(clause.count.maximum)
                self.assertEqual(clause.schemes, ("file",))
                self.assertEqual(set(clause.contexts), {Context.SELECTION, Context.BACKGROUND})
        self.assertEqual(catalog.get("open-in-emacsclient").executables, ("emacsclient", "emacs"))

    def test_literal_arguments_not_interpreted(self):
        raw = definition()
        raw["run"]["argv"] = ["example", "a b", "x=y", "", r"100% $HOME ; \\ literal"]
        self.assertEqual(parse(raw).run.args, tuple(raw["run"]["argv"][1:]))

    def test_backend_filter(self):
        raw = definition()
        raw["backends"] = {"include": ["pcmanfm-qt", "thunar"], "exclude": ["nemo"]}
        filt = parse(raw).backends
        self.assertTrue(filt.allows("thunar"))
        self.assertFalse(filt.allows("nemo"))
        self.assertFalse(filt.allows("dolphin"))

    def test_planned_helper(self):
        raw = definition()
        raw["run"] = {"helper": "duplicate", "args": [{"ref": "selection.path"}]}
        helper = parse(raw).run
        self.assertIsInstance(helper, Helper)
        self.assertEqual(helper.name, "duplicate")

    def test_bundled_catalog(self):
        catalog = load_catalog()
        self.assertEqual(len(catalog.actions), 14)
        ids = [a.id for a in catalog.actions]
        self.assertEqual(ids, sorted(set(ids)))
        meld = catalog.get("meld")
        self.assertEqual([clause.kind for clause in meld.match], [Kind.FILES, Kind.DIRECTORIES])
        for clause in meld.match:
            self.assertTrue(clause.count.includes(2))
            self.assertTrue(clause.count.includes(3))
            self.assertFalse(clause.count.includes(4))
        self.assertIsInstance(catalog.get("duplicate").run, Helper)
        follow = catalog.get("follow-symlink")
        self.assertIsInstance(follow.run, Helper)
        self.assertEqual(follow.run.args, (RefArgument(Reference.TARGET_PATHS),))
        self.assertEqual(follow.match[0].kind, Kind.SYMLINKS)
        self.assertEqual(follow.match[0].contexts, (Context.SELECTION, Context.BACKGROUND))
        with self.assertRaises(KeyError):
            catalog.get("missing")


class ValidationTests(unittest.TestCase):
    def test_invalid_yaml_scalar_constructors_are_catalog_errors(self):
        for text in ("schema_version: 2026-02-30", "schema_version: " + "9" * 5000):
            with self.subTest(text=text[:50]), self.assertRaisesRegex(CatalogError, "broken.yaml"):
                load_action(text, "broken.yaml")

    def test_invalid_unicode_rejected_before_backend_rendering(self):
        for value, diagnostic in (("\ud800", "Not JSON-compatible"),
                                  ("\udfff", "Not JSON-compatible"),
                                  ("\ufffe", "forbidden by XML"),
                                  ("\uffff", "forbidden by XML")):
            with self.subTest(value=ascii(value)):
                raw = definition()
                raw["name"]["en"] = value
                self.check_invalid(raw, diagnostic)
        raw = definition()
        raw["name"]["en"] = "Valid: ação \U0001f642"
        self.assertEqual(parse(raw).name.get(), raw["name"]["en"])

    def check_invalid(self, raw, expected):
        with self.assertRaises(CatalogError) as ctx:
            parse(raw)
        self.assertIn(expected, str(ctx.exception))
        self.assertIn("test.yaml:", str(ctx.exception))

    def test_required_fields(self):
        raw = definition()
        del raw["name"]
        self.check_invalid(raw, "name")

    def test_unknown_field(self):
        raw = definition()
        raw["unexpected"] = True
        self.check_invalid(raw, "unexpected")

    def test_bad_version(self):
        raw = definition()
        raw["schema_version"] = 2
        self.check_invalid(raw, "schema_version")

    def test_noninteger_counts(self):
        for count in [True, 1.0, 0, {"min": 1.0}]:
            with self.subTest(count=count):
                raw = definition()
                raw["match"][0]["count"] = count
                self.check_invalid(raw, "count")

    def test_invalid_range(self):
        raw = definition()
        raw["match"][0]["count"] = {"min": 5, "max": 2}
        self.check_invalid(raw, "Minimum count exceeds maximum")

    def test_two_run_types(self):
        raw = definition()
        raw["run"]["helper"] = "duplicate"
        self.check_invalid(raw, "/run")

    def test_no_executable_reference(self):
        raw = definition()
        raw["run"]["argv"][0] = {"ref": "selection.path"}
        self.check_invalid(raw, "/run")

    def test_unknown_reference(self):
        raw = definition()
        raw["run"]["argv"][1] = {"ref": "selection.basename"}
        self.check_invalid(raw, "selection.basename")

    def test_plural_prefix(self):
        raw = definition()
        raw["run"]["argv"][1] = {"ref": "selection.paths", "prefix": "--file="}
        self.check_invalid(raw, "plural reference")

    def test_local_reference_for_remote_clause(self):
        raw = definition()
        raw["match"].append({"count": 1, "kind": "directories", "schemes": ["sftp"]})
        self.check_invalid(raw, "Local path reference")
        raw["run"]["argv"][1] = {"ref": "selection.uri"}
        self.assertIsInstance(parse(raw).run, Command)

    def test_target_paths_rejects_prefix(self):
        raw = definition()
        raw["run"]["argv"][1] = {"ref": "target.paths", "prefix": "--file="}
        self.check_invalid(raw, "plural reference")

    def test_target_paths_rejects_any_remote_clause(self):
        raw = definition()
        raw["run"]["argv"][1] = {"ref": "target.paths"}
        for contexts in (["selection"], ["background"], ["selection", "background"]):
            with self.subTest(contexts=contexts):
                raw["match"] = [
                    {"kind": "any", "count": 1, "schemes": ["file"]},
                    {"kind": "any", "count": 1, "contexts": contexts,
                     "schemes": ["file", "sftp"]},
                ]
                self.check_invalid(raw, "Local path reference")

    def test_selection_reference_in_background(self):
        raw = definition()
        raw["match"][0]["contexts"] = ["selection", "background"]
        self.check_invalid(raw, "Selection reference cannot be used in background")

    def test_target_requires_one_directory(self):
        raw = definition()
        raw["run"]["argv"][1]["ref"] = "target.directory"
        raw["match"][0]["count"] = 2
        self.check_invalid(raw, "Target directory requires exactly one directory")

    def test_background_rejects_files_and_impossible_count(self):
        raw = definition()
        raw["run"]["argv"][1]["ref"] = "context.directory"
        raw["match"][0].update(contexts=["background"], kind="files", count=2)
        with self.assertRaises(CatalogError) as ctx:
            parse(raw)
        self.assertIn("Background requires directories", str(ctx.exception))
        self.assertIn("Background count must include one", str(ctx.exception))

    def test_backend_overlap(self):
        raw = definition()
        raw["backends"] = {"include": ["thunar"], "exclude": ["thunar"]}
        self.check_invalid(raw, "both included and excluded")

    def test_control_characters(self):
        raw = definition()
        raw["run"]["argv"].append("first\nsecond")
        self.check_invalid(raw, "Control characters")

    def test_duplicate_yaml_key(self):
        with self.assertRaisesRegex(CatalogError, "Duplicate mapping key"):
            load_action("id: a\nid: b\n")

    def test_non_string_yaml_key(self):
        with self.assertRaisesRegex(CatalogError, "Mapping keys must be strings"):
            load_action("true: value\n")

    def test_unsafe_yaml_tag(self):
        with self.assertRaises(CatalogError):
            load_action("!!python/object/apply:os.system ['echo NOT EXECUTED']")

    def test_recursive_alias(self):
        with self.assertRaisesRegex(CatalogError, "JSON-compatible"):
            load_action("&cycle [*cycle]")

    def test_malformed_yaml_and_multiple_documents(self):
        for text in ["a: [", "a: b\n---\nc: d"]:
            with self.subTest(text=text), self.assertRaises(CatalogError):
                load_action(text)

    def test_missing_english_label(self):
        raw = definition()
        del raw["name"]["en"]
        self.check_invalid(raw, "en")


class CatalogAndCliTests(unittest.TestCase):
    def test_duplicate_ids_and_aggregated_issues(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "a.yaml").write_text(yaml.safe_dump(definition()), encoding="utf-8")
            (root / "b.yml").write_text(yaml.safe_dump(copy.deepcopy(definition())), encoding="utf-8")
            (root / "c.yaml").write_text("no: [", encoding="utf-8")
            with self.assertRaises(CatalogError) as ctx:
                load_catalog(root)
            self.assertIn("Duplicate action ID", str(ctx.exception))
            self.assertIn("c.yaml", str(ctx.exception))

    def test_empty_catalog(self):
        with tempfile.TemporaryDirectory() as tmp, self.assertRaisesRegex(CatalogError, "No YAML"):
            load_catalog(Path(tmp))

    def test_nested_files_and_symlink_loop(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            nested = root / "nested"
            nested.mkdir()
            (nested / "example.yml").write_text(yaml.safe_dump(definition()), encoding="utf-8")
            (nested / "loop").symlink_to(root, target_is_directory=True)
            self.assertEqual(len(load_catalog(root).actions), 1)

    def test_cli_validate(self):
        output = io.StringIO()
        with redirect_stdout(output):
            self.assertEqual(main(["validate"]), 0)
        self.assertIn("Validated 14 action(s)", output.getvalue())

    def test_cli_locale(self):
        output = io.StringIO()
        with redirect_stdout(output):
            self.assertEqual(main(["list", "--locale", "pt_BR"]), 0)
        self.assertIn("Comparar com Meld", output.getvalue())
        self.assertIn("duplicate\thelper (available)", output.getvalue())
        self.assertIn("follow-symlink\thelper (available)", output.getvalue())

    def test_cli_accumulates_scalar_parse_errors(self):
        err = io.StringIO()
        with tempfile.TemporaryDirectory() as tmp, redirect_stderr(err):
            root = Path(tmp)
            (root / "invalid-date.yaml").write_text("schema_version: 2026-02-30")
            (root / "invalid-syntax.yaml").write_text("no: [")
            self.assertEqual(main(["validate", "--catalog", tmp]), 1)
        self.assertIn("invalid-date.yaml", err.getvalue())
        self.assertIn("invalid-syntax.yaml", err.getvalue())

    def test_cli_error_status(self):
        output = io.StringIO()
        with tempfile.TemporaryDirectory() as tmp, redirect_stderr(output):
            self.assertEqual(main(["validate", "--catalog", tmp]), 1)
        self.assertIn("No YAML action definitions", output.getvalue())


if __name__ == "__main__":
    unittest.main()
