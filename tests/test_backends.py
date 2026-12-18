"""Contract tests. Test adapters have no actual desktop integration."""

import unittest
from dataclasses import replace
from pathlib import Path

from fm_action_kit.backends import (
    Artifact,
    Backend,
    BackendCapabilities,
    BackendError,
    Compatibility,
    Diagnostic,
    DiagnosticCode,
    Feature,
    assess_action,
    required_features,
)
from fm_action_kit.loader import load_action, load_catalog
from fm_action_kit.model import Context, Kind, SelectionCount


def demo_action():
    return load_action("""
schema_version: 1
id: demo
name:
  en: Example
match:
  - count: 1
    kind: directories
run:
  argv: [emacs, {ref: selection.path}]
""")


def features(action, *, essential_only=False):
    return frozenset(
        item.feature for item in required_features(action)
        if item.essential or not essential_only
    )


class TestBackend(Backend):
    """Record rendering calls; synthetic output is not a native format."""

    __test__ = False  # pytest should not collect the fake adapter as a test class.

    def __init__(self, capabilities, *, aggregate=False, diagnostics=(), output=None,
                 implemented_runtime_checks=()):
        super().__init__(capabilities, implemented_runtime_checks=implemented_runtime_checks)
        self.aggregate = aggregate
        self.extra = diagnostics
        self.output = output
        self.calls = []

    def additional_diagnostics(self, action):
        return self.extra

    def _render(self, actions):
        self.calls.append(tuple(action.id for action in actions))
        if self.output is not None:
            return self.output
        if self.aggregate:
            return (Artifact("all.txt", "\n".join(action.id for action in actions)),)
        return tuple(Artifact(f"{action.id}.txt", action.id) for action in actions)


class RequirementTests(unittest.TestCase):
    def test_basic_matching_and_implicit_executable(self):
        self.assertEqual(features(demo_action()), {
            Feature.SELECTION_ONLY, Feature.COUNT_EXACT, Feature.KIND_DIRECTORIES,
            Feature.LOCAL_SCHEME, Feature.SINGLE_DEPENDENCY, Feature.DIRECT_COMMAND,
            Feature.SELECTION_PATH,
        })

    def test_all_count_shapes(self):
        action = demo_action()
        for count, expected in (
            (SelectionCount(1, 1), Feature.COUNT_EXACT),
            (SelectionCount(3, 3), Feature.COUNT_EXACT),
            (SelectionCount(1, None), Feature.COUNT_ANY),
            (SelectionCount(2, None), Feature.COUNT_MINIMUM),
            (SelectionCount(1, 3), Feature.COUNT_MAXIMUM),
            (SelectionCount(2, 3), Feature.COUNT_RANGE),
        ):
            with self.subTest(count=count):
                adjusted = replace(action, match=(replace(action.match[0], count=count),))
                self.assertIn(expected, features(adjusted))

    def test_contexts_and_kinds(self):
        action = demo_action()
        for contexts, expected in (
            ((Context.SELECTION,), Feature.SELECTION_ONLY),
            ((Context.BACKGROUND,), Feature.BACKGROUND_ONLY),
            ((Context.BACKGROUND, Context.SELECTION), Feature.SELECTION_AND_BACKGROUND),
        ):
            with self.subTest(contexts=contexts):
                # Requirements inspect normalized fields; real catalog validation
                # also checks that the run references are compatible with them.
                adjusted = replace(action, match=(replace(action.match[0], contexts=contexts),))
                self.assertIn(expected, features(adjusted))
        for kind, expected in (
            (Kind.FILES, Feature.KIND_FILES),
            (Kind.DIRECTORIES, Feature.KIND_DIRECTORIES),
            (Kind.SYMLINKS, Feature.KIND_SYMLINKS),
            (Kind.ANY, Feature.KIND_ANY),
        ):
            with self.subTest(kind=kind):
                adjusted = replace(action, match=(replace(action.match[0], kind=kind),))
                self.assertIn(expected, features(adjusted))

    def test_meld_preserves_both_alternatives(self):
        action = load_catalog().get("meld")
        requirements = required_features(action)
        locations = {(r.feature, r.location) for r in requirements}
        self.assertIn((Feature.MATCH_ALTERNATIVES, "/match"), locations)
        self.assertIn((Feature.SELECTION_CONTEXT, "/match/0/contexts"), locations)
        self.assertIn((Feature.SELECTION_CONTEXT, "/match/1/contexts"), locations)
        self.assertNotIn(Feature.SELECTION_ONLY, features(action))
        self.assertIn((Feature.KIND_FILES, "/match/0/kind"), locations)
        self.assertIn((Feature.KIND_DIRECTORIES, "/match/1/kind"), locations)
        self.assertIn((Feature.COUNT_RANGE, "/match/0/count"), locations)
        self.assertIn((Feature.COUNT_RANGE, "/match/1/count"), locations)

    def test_selection_context_restriction_depends_on_other_predicates(self):
        # Files and counts above one cannot match the effective background directory.
        action = demo_action()
        for kind, count in (
            (Kind.FILES, SelectionCount(1, 1)),
            (Kind.SYMLINKS, SelectionCount(2, None)),
            (Kind.DIRECTORIES, SelectionCount(2, 3)),
            (Kind.ANY, SelectionCount(2, None)),
        ):
            with self.subTest(kind=kind, count=count):
                adjusted = replace(action, match=(replace(action.match[0], kind=kind,
                                                           count=count),))
                self.assertIn(Feature.SELECTION_CONTEXT, features(adjusted))
                self.assertNotIn(Feature.SELECTION_ONLY, features(adjusted))
        self.assertIn(Feature.SELECTION_ONLY, features(load_catalog().get("duplicate")))
        follow = load_catalog().get("follow-symlink")
        self.assertIn(Feature.SELECTION_AND_BACKGROUND, features(follow))
        selected = replace(follow, match=(replace(follow.match[0], contexts=(Context.SELECTION,)),))
        self.assertIn(Feature.SELECTION_ONLY, features(selected))

    def test_terminal_prefix_and_directory_reference(self):
        action = load_catalog().get("open-in-qterminal")
        self.assertTrue({
            Feature.SELECTION_AND_BACKGROUND, Feature.TARGET_DIRECTORY,
            Feature.PREFIXED_REFERENCE,
        } <= features(action))

    def test_remote_uris_and_mixed_mime_patterns(self):
        action = load_action("""
schema_version: 1
id: example
name: {en: Example}
match:
  - count: {min: 2}
    kind: files
    schemes: [file, sftp]
    mime_types: [text/plain, image/*]
    patterns: ["*.txt", "*.png"]
run:
  argv: [example, "--flag", {ref: selection.uris}]
""")
        self.assertTrue({
            Feature.SCHEME_LIST, Feature.MIME_TYPES, Feature.MIME_WILDCARDS,
            Feature.FILENAME_PATTERNS, Feature.SELECTION_URIS, Feature.LITERAL_ARGUMENTS,
            Feature.COUNT_MINIMUM,
        } <= features(action))
        self.assertNotIn(Feature.LOCAL_SCHEME, features(action))

    def test_all_reference_kinds(self):
        for ref, feature in (
            ("selection.path", Feature.SELECTION_PATH),
            ("selection.paths", Feature.SELECTION_PATHS),
            ("selection.uri", Feature.SELECTION_URI),
            ("selection.uris", Feature.SELECTION_URIS),
            ("context.directory", Feature.CONTEXT_DIRECTORY),
            ("target.directory", Feature.TARGET_DIRECTORY),
            ("target.paths", Feature.TARGET_PATHS),
        ):
            with self.subTest(ref=ref):
                action = load_action(f"""
schema_version: 1
id: example
name: {{en: Example}}
match: [{{count: 1, kind: directories}}]
run:
  argv: [example, {{ref: {ref}}}]
""")
                self.assertIn(feature, features(action))

    def test_helper_command_and_multiple_dependencies(self):
        action = load_action("""
schema_version: 1
id: example
name: {en: Example}
requires: {executables: [one, two]}
match: [{count: 1, kind: any}]
run:
  helper: helper
  args: [{ref: selection.path}]
""")
        self.assertIn(Feature.HELPER_COMMAND, features(action))
        self.assertIn(Feature.MULTIPLE_DEPENDENCIES, features(action))
        self.assertNotIn(Feature.DIRECT_COMMAND, features(action))

    def test_optional_presentation_requirements(self):
        action = load_catalog().get("meld")
        self.assertEqual(features(action) - features(action, essential_only=True), {
            Feature.LOCALIZED_NAME, Feature.DESCRIPTION, Feature.LOCALIZED_DESCRIPTION,
            Feature.ICON,
        })


class AssessmentTests(unittest.TestCase):
    def test_default_denial(self):
        result = assess_action(demo_action(), BackendCapabilities("example"))
        self.assertIs(result.compatibility, Compatibility.UNSUPPORTED)
        self.assertTrue(all(d.code is DiagnosticCode.MISSING_CAPABILITY
                            for d in result.diagnostics))

    def test_capabilities_immutable(self):
        declared = {Feature.COUNT_EXACT}
        caps = BackendCapabilities("example", native=declared)
        declared.clear()
        self.assertIn(Feature.COUNT_EXACT, caps.native)
        self.assertIs(caps.support_for(Feature.COUNT_RANGE), Compatibility.UNSUPPORTED)

    def test_invalid_capabilities(self):
        for kwargs in (
            {"backend_id": "../bad"},
            {"backend_id": "example", "native": {Feature.COUNT_EXACT},
             "runtime_checks": {Feature.COUNT_EXACT}},
            {"backend_id": "example", "runtime_checks": {Feature.PREFIXED_REFERENCE}},
            {"backend_id": "example", "runtime_checks": {Feature.SELECTION_PATHS}},
            {"backend_id": "example", "runtime_checks": {Feature.TARGET_PATHS}},
            {"backend_id": "example", "runtime_checks": {Feature.DIRECT_COMMAND}},
            {"backend_id": "example", "runtime_checks": {Feature.SELECTION_AND_BACKGROUND}},
            {"backend_id": "example", "native": {"unknown-feature"}},
        ):
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                BackendCapabilities(**kwargs)

    def test_fully_native(self):
        action = demo_action()
        result = assess_action(action, BackendCapabilities("example", native=features(action)))
        self.assertEqual(result.diagnostics, ())
        self.assertIs(result.compatibility, Compatibility.NATIVE)

    def test_target_paths_requires_distinct_native_capability(self):
        action = load_catalog().get("open-in-emacs")
        self.assertIn(Feature.TARGET_PATHS, features(action, essential_only=True))
        self.assertIn(Feature.SELECTION_AND_BACKGROUND, features(action))
        self.assertNotIn(Feature.SELECTION_PATHS, features(action))
        available = features(action) - {Feature.TARGET_PATHS} | {
            Feature.SELECTION_PATHS, Feature.TARGET_DIRECTORY,
        }
        result = TestBackend(BackendCapabilities("example", native=available)).generate([action])
        self.assertEqual(result.artifacts, ())
        self.assertEqual(result.skipped_action_ids, ("open-in-emacs",))
        self.assertIs(result.assessments[0].compatibility, Compatibility.UNSUPPORTED)
        self.assertEqual(result.assessments[0].diagnostics[0].feature, Feature.TARGET_PATHS)

    def test_missing_presentation_warns_but_allows(self):
        action = load_catalog().get("meld")
        result = assess_action(action, BackendCapabilities(
            "example", native=features(action, essential_only=True)
        ))
        self.assertIs(result.compatibility, Compatibility.NATIVE)
        self.assertEqual(len(result.diagnostics), 4)
        self.assertTrue(all(d.code is DiagnosticCode.PRESENTATION_UNAVAILABLE
                            and d.severity == "warning" for d in result.diagnostics))

    def test_runtime_requirement(self):
        action = demo_action()
        caps = BackendCapabilities(
            "example", native=features(action) - {Feature.COUNT_EXACT},
            runtime_checks={Feature.COUNT_EXACT},
        )
        result = assess_action(action, caps)
        self.assertIs(result.compatibility, Compatibility.RUNTIME_VALIDATION)
        self.assertEqual(result.diagnostics[0].code, DiagnosticCode.RUNTIME_CHECK_REQUIRED)
        self.assertEqual(result.diagnostics[0].location, "/match/0/count")

    def test_unsupported_outranks_runtime(self):
        action = demo_action()
        caps = BackendCapabilities(
            "example", native=features(action) - {Feature.COUNT_EXACT, Feature.LOCAL_SCHEME},
            runtime_checks={Feature.COUNT_EXACT},
        )
        result = assess_action(action, caps)
        self.assertIs(result.compatibility, Compatibility.UNSUPPORTED)
        self.assertEqual({item.severity for item in result.diagnostics}, {"warning", "error"})

    def test_missing_one_meld_alternative_blocks_whole_action(self):
        action = load_catalog().get("meld")
        caps = BackendCapabilities("example", native=features(action) - {Feature.KIND_FILES})
        result = assess_action(action, caps)
        self.assertIs(result.compatibility, Compatibility.UNSUPPORTED)
        self.assertEqual(len(result.diagnostics), 1)
        self.assertEqual(result.diagnostics[0].location, "/match/0/kind")

    def test_backend_filter(self):
        action = load_action("""
schema_version: 1
id: filtered
name: {en: Filtered}
match: [{count: 1, kind: files}]
run: {argv: [example]}
backends: {include: [other]}
""")
        result = assess_action(action, BackendCapabilities("example", native=features(action)))
        self.assertIs(result.compatibility, Compatibility.UNSUPPORTED)
        self.assertEqual(result.diagnostics[0].code, DiagnosticCode.BACKEND_FILTERED)


class GenerationTests(unittest.TestCase):
    def test_native_per_action_artifacts(self):
        action = demo_action()
        other = replace(action, id="another")
        backend = TestBackend(BackendCapabilities("example", native=features(action)))
        result = backend.generate([action, other])
        self.assertEqual(backend.calls, [("another", "demo")])
        self.assertEqual(result.generated_action_ids, ("another", "demo"))
        self.assertEqual(result.skipped_action_ids, ())
        self.assertEqual([a.path for a in result.artifacts], ["another.txt", "demo.txt"])

    def test_aggregate_artifact(self):
        action = demo_action()
        other = replace(action, id="another")
        backend = TestBackend(BackendCapabilities("example", native=features(action)), aggregate=True)
        result = backend.generate([action, other])
        self.assertEqual(result.artifacts, (Artifact("all.txt", "another\ndemo"),))
        self.assertEqual(result.generated_action_ids, ("another", "demo"))

    def test_unsupported_and_runtime_are_not_rendered(self):
        action = demo_action()
        meld = load_catalog().get("meld")
        terminal = load_catalog().get("open-in-qterminal")
        all_native = features(action) | features(meld) | features(terminal)
        caps = BackendCapabilities(
            "example",
            native=all_native - {Feature.COUNT_RANGE, Feature.TARGET_DIRECTORY},
            runtime_checks={Feature.COUNT_RANGE},
        )
        backend = TestBackend(caps)
        result = backend.generate([meld, terminal, action])
        self.assertEqual(backend.calls, [("demo",)])
        self.assertEqual(result.generated_action_ids, ("demo",))
        self.assertEqual(result.skipped_action_ids, ("meld", "open-in-qterminal"))
        self.assertIn(DiagnosticCode.RUNTIME_GENERATION_DEFERRED,
                      {d.code for d in result.assessments[1].diagnostics})
        self.assertEqual(result.artifacts, (Artifact("demo.txt", "demo"),))

    def test_all_runtime_predicates_must_be_implemented(self):
        action = demo_action()
        checks = {Feature.LOCAL_SCHEME, Feature.SINGLE_DEPENDENCY}
        caps = BackendCapabilities(
            "example", native=features(action) - checks, runtime_checks=checks
        )
        partial = TestBackend(caps, implemented_runtime_checks={Feature.LOCAL_SCHEME})
        self.assertEqual(partial.generate([action]).skipped_action_ids, ("demo",))
        self.assertEqual(partial.calls, [])
        backend = TestBackend(caps, implemented_runtime_checks=checks)
        result = backend.generate([action])
        self.assertEqual(result.generated_action_ids, ("demo",))
        self.assertEqual(result.skipped_action_ids, ())
        self.assertEqual(result.artifacts, (Artifact("demo.txt", "demo"),))
        self.assertIs(result.assessments[0].compatibility, Compatibility.RUNTIME_VALIDATION)
        self.assertNotIn(DiagnosticCode.RUNTIME_GENERATION_DEFERRED,
                         {d.code for d in result.assessments[0].diagnostics})

    def test_implemented_guard_cannot_override_unsupported(self):
        action = demo_action()
        checks = {Feature.LOCAL_SCHEME}
        caps = BackendCapabilities(
            "example", native=features(action) - checks - {Feature.SELECTION_PATH},
            runtime_checks=checks,
        )
        backend = TestBackend(caps, implemented_runtime_checks=checks)
        self.assertEqual(backend.generate([action]).skipped_action_ids, ("demo",))
        self.assertEqual(backend.calls, [])
        with self.assertRaisesRegex(BackendError, "must be declared"):
            TestBackend(caps, implemented_runtime_checks={Feature.SELECTION_PATH})

    def test_no_supported_actions_does_not_call_renderer(self):
        backend = TestBackend(BackendCapabilities("example"))
        result = backend.generate([demo_action()])
        self.assertEqual(backend.calls, [])
        self.assertEqual(result.artifacts, ())
        self.assertEqual(result.skipped_action_ids, ("demo",))

    def test_empty_input(self):
        backend = TestBackend(BackendCapabilities("example"))
        self.assertEqual(backend.generate([]).artifacts, ())
        self.assertEqual(backend.calls, [])

    def test_backend_specific_constraint_is_additive(self):
        action = demo_action()
        diagnostic = Diagnostic(DiagnosticCode.BACKEND_CONSTRAINT, "/run",
                                "Cannot transport this command safely", Compatibility.UNSUPPORTED)
        backend = TestBackend(
            BackendCapabilities("example", native=features(action) - {Feature.COUNT_EXACT}),
            diagnostics=(diagnostic,),
        )
        result = backend.generate([action])
        self.assertEqual(result.artifacts, ())
        self.assertEqual(len(result.assessments[0].diagnostics), 2)

    def test_duplicate_actions_rejected(self):
        action = demo_action()
        backend = TestBackend(BackendCapabilities("example", native=features(action)))
        with self.assertRaisesRegex(BackendError, "Duplicate action IDs"):
            backend.generate([action, action])

    def test_invalid_artifact_paths_and_content(self):
        for path in ("", ".", "../x", "/etc/passwd", "a/../x", "a//x", "a/./x",
                     "a/", "a\\x", "a\x00x", "\ud800", Path("x")):
            with self.subTest(path=repr(path)), self.assertRaises(BackendError):
                Artifact(path, "text")
        for content in ("x\x00y", "\ud800", b"bytes"):
            with self.subTest(content=repr(content)), self.assertRaises(BackendError):
                Artifact("a.txt", content)

    def test_valid_nested_artifact(self):
        self.assertEqual(Artifact("actions/demo.desktop", "é\n").path, "actions/demo.desktop")

    def test_renderer_output_checked(self):
        action = demo_action()
        caps = BackendCapabilities("example", native=features(action))
        for output, error in (
            ((), "no artifacts"),
            (("wrong type",), "Artifact objects"),
            ((Artifact("a", ""), Artifact("a", "")), "duplicate artifact"),
            ((Artifact("a", ""), Artifact("a/b", "")), "Conflicting artifact"),
        ):
            with self.subTest(output=output), self.assertRaisesRegex(BackendError, error):
                TestBackend(caps, output=output).generate([action])


if __name__ == "__main__":
    unittest.main()
