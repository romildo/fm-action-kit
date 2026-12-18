# Changelog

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
