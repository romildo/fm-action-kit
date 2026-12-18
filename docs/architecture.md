# Architecture and development roadmap

## Phase 1: completed scope

- `schemas/action.schema.json`: JSON Schema Draft 2020-12, version 1.
- `model.py`: immutable typed objects; no file-manager syntax.
- `loader.py`: strict safe YAML parsing, normalization, deterministic catalog
  discovery, aggregate diagnostics and ID uniqueness.
- `validator.py`: structural and semantic validation.
- `resources.py`: canonical resources in the checkout and packaged wheel.
- `cli.py`: read-only validation and inspection commands.
- `actions/`: initial catalog, organized by purpose.
- `tests/`: model, schema, loader, catalog, and CLI tests.

Only PyYAML and jsonschema are runtime dependencies. The project uses argparse
and standard-library data classes. The build system is Hatchling.

## Phase 2: backend generators

### Phase 2.1: common backend contract (implemented)

The [backend contract](backends.md) defines explicit native and runtime-check
capability declarations, normalized-action feature extraction, structured
diagnostics and an abstract collection renderer. Unsupported and
runtime-dependent actions are skipped in this stage; unavailable
presentation metadata produces warnings without weakening matching
conditions. Rendering produces only in-memory text artifacts with validated
relative paths. Aggregate rendering accommodates both file-per-action and
single-file formats.

### Phase 2.2: DES-EMA and PCManFM-Qt (implemented)

The shared `backends/desema.py` serializer separates keyfile escaping from
native matching and command expansion. `backends/pcmanfm_qt.py` implements
the actual libfm-qt 2.4.0 conditions and field codes. `output.py` writes
flat, collision-free files to an explicitly chosen directory; the CLI
exposes whole-catalog and selective generation.

Nine initial direct commands generate natively; the two helper definitions
remain unsupported until their implementations exist. See
[PCManFM-Qt generation](pcmanfm-qt.md) for source references, limitations
and the outstanding desktop smoke tests.

### Phase 2.2.1: generalized target paths and Emacs Client (implemented)

Add the portable plural `target.paths` reference to schema version 1.
Selection context expands to all selected local paths; background context
expands to the current directory as one argument. Backends must explicitly
declare support for this reference, independently of selection-only path
references. This is an additive extension of the development schema.

Generalize Emacs to accept multiple files and directories, including mixed
selections, while retaining the directory background. Add a separate
Emacs Client launcher with a new graphical frame, no wait, and automatic
daemon startup when no server is available. The catalog now has twelve
definitions, ten of which can be generated natively for PCManFM-Qt.

### Phase 2.3: Thunar adapter (implemented)

Generate a single `uca.xml` document for Thunar 4.20.6, retaining the flat
output writer's no-overwrite policy. Disjoint match alternatives become
separate entries; overlapping or otherwise unrepresentable predicates are
rejected. Thunar uses its own local-path, type, count and glob matching;
the adapter adds explicit runtime guards for exact file URI schemes and
executable dependency predicates.

The shared backend contract now permits rendering a runtime-validation
action only when every required runtime check has been explicitly
implemented. Guarded actions retain warnings and are not declared native.
No helper commands or installer are introduced. The ten direct actions
generate as eleven entries (Meld has two). See [Thunar generation](thunar.md)
for source references, compatibility limitations and desktop smoke tests.

## Phase 3: runtime helpers

### Phase 3.1: Duplicate (implemented)

- Allowlisted `run-helper duplicate -- PATH` CLI, independent of catalog
  loading. No arbitrary helper names are executed.
- Copy regular files, directories and literal link objects to a private
  sibling staging directory, including dangling and cyclic symlinks.
  Reject special files anywhere in a tree and detected source changes.
- Publish under timestamped (default) or numbered sibling names, preserving
  common compound archive extensions. Use Linux `renameat2` and
  `RENAME_NOREPLACE`, retrying existing destinations, including dangling
  links; refuse filesystems without atomic non-replacing rename.
- Render the registered helper through existing argument serializers,
  with an implicit dependency on the dispatcher and an exact helper signature.
  Thunar's working-directory contract permits a conservative selection-only
  runtime check. PCManFM-Qt cannot distinguish the unrestricted Duplicate
  invocation from a folder background, so the bundled action remains
  skipped there; custom file-only versions are representable.

See [Runtime helpers](runtime-helpers.md) for metadata and concurrency
limitations, source references and smoke tests.

### Phase 3.2: Follow Symbolic Links (implemented)

- Resolve existing targets of local symbolic links; reject invalid, mixed,
  dangling and cyclic inputs before requesting any reveal.
- Deduplicate canonical file URIs in input order and send a typed
  FileManager1.ShowItems D-Bus request using gdbus.
- Register helper-specific executable dependencies and link-kind guards.
- Generate the bundled action for both PCManFM-Qt and Thunar. Allow
  directory-link backgrounds explicitly for this read-only operation. Use
  ShowIfTrue menu matching in PCManFM-Qt and link-object runtime validation
  in both. Retain strict selection-only checks for representable custom
  definitions.
- Test real GLib argument parsing and a private mock FileManager1 service.

### Phase 3.3: Append images (implemented)

- Register a shared ImageMagick 7 helper and two context-menu actions.
- GUI natural filename order, CLI input order; vertical/horizontal
  composition without scaling; transparent padding by default.
- Validate supported static raster files, stage under controlled filenames
  and publish complete results without overwriting existing paths.
- Automatic timestamped PNG in a shared directory or explicit output path.
- Both backends use an image MIME predicate and require `magick`; Thunar
  maps `image/*` to its native image category.

## Phase 4: install and manage (implemented)

Selective installs, dependency checks, stable IDs, dry-run previews, ownership
tracking, safe backups, uninstall and explicit conflict resolution (force
or relinquish ownership). Respect XDG paths and preserve unmanaged
entries. For PCManFM-Qt, generate individual files. For Thunar, merge entries
without replacing unmanaged actions. Detect read-only configurations.
Keep generation independent of installation to support NixOS/Home Manager.
The management layer consumes backend artifacts without changing the generation
contract. See [installation and management](installation.md) for the ownership
and recovery protocol, command semantics and limitations.

## Phase 5: release 0.1.0

- **5.1 — Architecture and code review (implemented):** review the validation,
  backend, runtime and management contracts, address reproduced defects, and
  record remaining release gates in the [release readiness review](release-readiness.md).
- **5.2 — Desktop integration:** verify the generated actions and management
  workflow on real PCManFM-Qt and Thunar sessions, recording versions,
  results and known native limitations. The [desktop integration protocol](desktop-testing.md)
  and [results template](desktop-test-results.md) define the manual acceptance gate.
- **5.3 — Packaging and documentation:** verify clean source and wheel
  installation, development on NixOS, dependency documentation and release
  metadata. Keep declarative system-wide integration in Phase 6.
- **5.4 — Release:** after review and acceptance of the preceding gates,
  finalize version 0.1.0, tag and publish.

The default terminal, wallpaper and further image actions need additional
backend and behavior design. Root actions remain deferred; the legacy test
action is a fixture only.

## Phase 6: additional backends and distribution

Dolphin, Nemo, other DES-EMA-compatible managers, declarative NixOS support,
menu grouping and ordering if supported, additional translations.
