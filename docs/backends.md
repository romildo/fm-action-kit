# Backend contract

Phase 2.1 establishes a backend-independent assessment and generation
interface. The concrete adapters are [PCManFM-Qt](pcmanfm-qt.md) (Phase 2.2)
and [Thunar](thunar.md) (Phase 2.3).

## Modules

- `backends/capabilities.py`: capability declarations and requirement
  extraction from normalized action definitions.
- `backends/diagnostics.py`: structured, per-action compatibility assessment.
- `backends/base.py`: abstract backend, generation result and text artifacts.
- `backends/desema.py`: reusable DES-EMA keyfile serialization.
- `backends/pcmanfm_qt.py`: PCManFM-Qt-specific matching and rendering.
- `backends/thunar.py`: aggregate UCA XML and guarded shell argument transport.
- `runtime/`: allowlisted helper signatures, dispatcher and implemented operations.
- `output.py`: explicit flat artifact output, separate from installation.

The Phase 2.2.1 extension adds `target.paths` to schema version 1 and the
normalized action model. The public API is
exported from `fm_action_kit.backends`.

## Capability declarations

A backend declares its identifier and two disjoint feature sets:

```python
from fm_action_kit.backends import BackendCapabilities, Feature

capabilities = BackendCapabilities(
    "example",
    native=frozenset({
        Feature.SELECTION_CONTEXT,
        Feature.COUNT_EXACT,
        Feature.KIND_FILES,
        Feature.LOCAL_SCHEME,
        Feature.DIRECT_COMMAND,
        Feature.SELECTION_PATHS,
        Feature.SINGLE_DEPENDENCY,
    }),
)
```

This is an illustrative capability set, not an actual supported backend.
Omitted features are unsupported. Native support means the backend can
represent the feature without changing the required semantics, subject to
its checks of concrete values and combinations. The capability set is a
coarse declaration; the adapter must add further diagnostics when specific
values or combinations cannot be rendered accurately.

| Feature group | Meaning |
| --- | --- |
| Alternatives | Entire OR of matching clauses; clauses must not be silently dropped |
| Contexts | Selection exposure, selection-only restriction, background-only restriction, or both contexts |
| Counts | Exact, unrestricted positive count, lower bound, upper bound, bounded range |
| Object kinds | All effective items must satisfy the requested kind; links are link objects |
| Schemes | Local-only or explicit allowed scheme list, applied to all effective items |
| MIME types and patterns | Per-item positive matches, preserving exact versus wildcard MIME and basename patterns |
| Dependencies | One or multiple required executables; native support must enforce all declared dependencies |
| Execution | Direct commands or available registered helper implementations |
| Arguments | Faithful literal arguments, each semantic reference, and optional reference prefix |
| Presentation | Localized label, description, localized description, icon; best effort with diagnostics |

The packaged helper dispatcher `fm-action-kit` is an implicit executable
dependency for helper definitions, counted with any registered helper-specific
and explicitly declared executables (for example, `gdbus` for Follow Symbolic Links). The first implemented helper, Duplicate, requires exactly one
unprefixed `selection.path` reference and one file-scheme selection. Its
compiler passes the full selection (`selection.paths` transport) to the
one-path dispatcher, which refuses a multi-item invocation even if the
native exact count predicate was bypassed. Unknown helper IDs and invalid
signatures are rejected by the concrete adapters.

The feature enumeration distinguishes singular and plural references as they
must preserve different argument boundaries. In particular, `target.paths`
is distinct from `selection.paths`: a backend declaring
`Feature.TARGET_PATHS` must transport all effective local items, including
the current directory as a single argument from the background. This
transport capability cannot be supplied by a runtime predicate guard.

A selection-only clause can implicitly exclude background invocation: the
action model defines background as one effective directory. If kind excludes
ordinary directories or count excludes one, the clause needs selection exposure
(`SELECTION_CONTEXT`) but not an explicit selection-only discriminator
(`SELECTION_ONLY`). This inference is valid only if the adapter faithfully
represents the count and kind semantics of the effective background item.
For example, Meld's two- or three-item clauses exclude directory background,
whereas a single-item duplication clause cannot rely on that inference.
A single symbolic link also needs a context discriminator because the
current folder may itself be addressed through a directory symlink.

Runtime-checkable features are limited to predicates, not missing command or
argument transports or missing menu exposure. A backend declaring a runtime
check must be able to show the action for a superset of intended invocations
and pass all input needed to the guard. A guard cannot expose an action in a
missing menu, reconstruct an unavailable full selection, distinguish an
unobservable invocation context, or safely repair an incorrectly transported
argument. The `SELECTION_ONLY` or `BACKGROUND_ONLY` runtime features are
permissible only when the intended context can actually be observed and
its menu can be reached.

## Compatibility assessment

```python
from fm_action_kit.backends import assess_action
from fm_action_kit.loader import load_catalog

action = load_catalog().get("vscode-diff")
assessment = assess_action(action, capabilities)
print(assessment.compatibility)
for diagnostic in assessment.diagnostics:
    print(diagnostic.severity, diagnostic.code, diagnostic.location, diagnostic.message)
```

An assessment records the action ID, backend ID, requirements, and a tuple
of structured diagnostics. Locations are JSON-pointer-like paths in the
original action definition, including fields filled by defaults during
normalization. Each diagnostic includes a stable code, optional feature,
message, and compatibility impact.

| Compatibility | Meaning | Generate? |
| --- | --- | --- |
| Native | All essential features can be represented; presentation warnings are allowed | Yes |
| Runtime validation | No unsupported essential feature, but one or more guards are required | Only if every required guard is implemented |
| Unsupported | A mandatory feature or backend constraint cannot be represented, or the action excludes the backend | No |

Unsupported takes precedence over runtime validation. An incompatible
alternative prevents generation of the entire action, rather than producing
a subset of its behavior. A missing optional icon or translation does not
change the matching or invocation semantics, but it produces a warning.
The backend must still provide a usable action label.

## Concrete adapter interface

Extend `Backend`, declare `BackendCapabilities` in its constructor, and
implement `_render(actions)` for a tuple of compatible, normalized actions.
A backend with verified runtime guards explicitly passes
`implemented_runtime_checks` to the constructor. This set must be a subset
of its declared runtime-checkable capabilities. By default it is empty.
The public `assess(action)` and `generate(actions)` entry points implement
the common policy. Override `additional_diagnostics(action)` for constraints
not expressible by a feature set. These diagnostics may only add
restrictions or presentation warnings; the common assessment is preserved.

Callers pass a catalog's `actions` tuple (or another iterable of validated
actions) to `generate`. For each call:

1. Sort actions by stable ID and reject duplicate IDs.
2. Assess each whole action, including backend include/exclude filters.
3. Retain native actions and actions for which every required runtime guard
   is explicitly implemented. Record a deferred-generation diagnostic for
   any other runtime-validation action; skip unsupported actions.
4. Invoke the renderer at most once with the retained actions.
5. Validate the returned artifacts and sort them by path.

Rendering a collection, rather than a single action per call, supports
both one file per action (DES-EMA) and a shared file (Thunar XML).
The renderer must represent every action it receives, without attempting
to silently filter or weaken any action. If rendering cannot succeed, it
must raise an error rather than return incomplete content. The common layer
cannot inspect native syntax or verify semantic fidelity of concrete output;
adapter tests and desktop integration tests are required.

`GenerationResult` provides per-action assessments, generated and skipped
action IDs (based on actual rendering eligibility rather than compatibility
level alone), and a tuple of `Artifact` objects. Each artifact is UTF-8 text
with a canonical output-relative POSIX path. Absolute paths, parent traversal,
noncanonical names, control characters, invalid UTF-8, duplicate paths and
file/directory collisions are rejected. Artifacts are in memory only;
the contract does not write files, follow filesystem links, merge existing
configurations, or execute actions. The separate Phase 2.2 writer checks
flat destination paths and refuses existing files and symbolic links.

The `generate` CLI selects a renderer by backend ID. Thunar integrates
runtime guards for local URI schemes, executable dependencies and (only
for Duplicate) selection-only context. The latter guard relies on the
provider's working-directory contract; direct commands cannot use it.
PCManFM-Qt continues to use only its declared native predicates.
Such actions still have runtime-validation compatibility and warning
diagnostics; checking at launch does not hide menu entries. Selective
generation and `--strict` require all requested actions to be emitted,
including those with implemented guards. They do not require all predicates
to be native. The separate [management layer](installation.md) consumes
backend artifacts; no catalog commands are executed during generation or
installation. Adapters must not declare helper-command support
unless the named helper can actually be dispatched safely.

## Testing

`tests/test_backends.py` provides synthetic backends for both per-action
artifacts and aggregate output. This verifies generic contract behavior
without implying actual file-manager compatibility. `tests/test_pcmanfm_qt.py`
adds native rendering tests, GLib parsing tests and PCManFM-Qt-specific checks.
`tests/test_thunar.py` tests XML, source-derived matching, real POSIX shell
execution of harmless fixture commands, and (when available) actual
libxfce4util field-code expansion. Desktop integration remains a separate
test step.
