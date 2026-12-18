# Changelog

## [0.1.0.dev3] — Phase 2.2.1

- Add the plural, local `target.paths` reference for selected items and the
  displayed directory in background context, with a separate native backend
  capability and PCManFM-Qt `%F` mapping.
- Generalize Open in Emacs to multiple files, directories and mixed selections.
- Add Open in Emacs Client, creating a new graphical frame in the server
  with no wait and automatic daemon startup when needed.
- Extend semantic validation coverage, native-generation and GLib argv
  tests, and the installed-wheel smoke test for the expanded catalog.

Twelve definitions are bundled, ten native for PCManFM-Qt and two deferred
helpers. Existing schema version 1 definitions remain valid.

## [0.1.0.dev2] — Phase 2.2

- Add a reusable DES-EMA serializer and native PCManFM-Qt adapter based on
  libfm-qt 2.4.0 condition evaluation and field-code expansion.
- Generate the nine compatible, direct-command actions; report unsupported
  features and skip the two planned runtime helpers.
- Add the `generate` CLI, selective and strict generation, and exclusive
  artifact creation without overwriting existing files.
- Test native count and kind predicates, context restrictions, localization,
  GLib keyfile and argument parsing, and installed-wheel generation.
- Document PCManFM-Qt-specific semantics and a manual desktop test procedure.

Thunar, runtime helpers and installation remain planned.

## [0.1.0.dev1] — Phase 2.1

- Add explicit backend capability declarations and action requirement extraction.
- Assess native, runtime-validation and unsupported actions with structured diagnostics.
- Provide a common collection renderer contract with in-memory UTF-8 artifacts.
- Reject unsafe artifact paths and output collisions; defer runtime-dependent generation.
- Document and test the contract with synthetic per-action and aggregate backends.

Native file-manager adapters, runtime execution and installation remain planned.

## [0.1.0.dev0] — Phase 1

- Introduce the versioned action schema and typed normalized model.
- Add strict safe YAML parsing, semantic checks and unique-ID validation.
- Provide read-only `validate` and `list` commands.
- Add eleven localized initial action definitions; helper definitions are planned.
- Establish packaging metadata, docs, tests and CI configuration.

No backend generators, action execution, installation, or final release yet.
