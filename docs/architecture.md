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

- Duplicate: preserve symbolic links, including dangling links; do not
  overwrite any existing destination; atomic collision handling; preserve
  numbered naming with last suffix on files, full name for directories;
  reject special files; surface errors and a nonzero status.
- Follow links: resolve final existing targets relative to the link parent;
  handle dangling/cyclic links; encode file URIs; invoke a typed D-Bus
  ShowItems request or a suitable backend-specific reveal operation.
- Append images: explicit input order, explicit output path, no silent overwrite.

Implement helper dispatch only after the operations are ready. Do not execute
arbitrary helper names from catalog files.

## Phase 4: install and manage

Selective installs, dependency checks, stable IDs, dry-run previews, ownership
tracking, safe backups and uninstall. Respect XDG paths and preserve unmanaged
entries. For PCManFM-Qt, generate individual files. For Thunar, merge entries
without replacing unmanaged actions. Detect read-only configurations.
Keep generation independent of installation to support NixOS/Home Manager.

## Phase 5: release 0.1.0

Desktop integration testing on PCManFM-Qt and Thunar, actual runtime tests for
helpers, complete documentation, packaging, user review. The default terminal,
wallpaper and image actions need additional backend and behavior design.
Root actions remain deferred; the legacy test action is a fixture only.

## Phase 6: additional backends and distribution

Dolphin, Nemo, other DES-EMA-compatible managers, declarative NixOS support,
menu grouping and ordering if supported, additional translations.
