# Changelog

## [0.1.0.dev9] — Phase 5.1

- Convert malformed YAML scalar constructor failures and invalid Unicode into
  normal catalog diagnostics, before rendering either backend.
- Report unresolved image parent directories, including circular symlinks,
  without a traceback.
- Refuse recovery before any restoration if the pending transaction marker
  cannot be cleared.
- Require nonempty effective URI expansion in Thunar's local-scheme guard.
  Existing managed Thunar actions can receive the revised command via update;
  local edits remain protected.
- Record the architecture review and remaining desktop, packaging and release
  acceptance gates.

## [0.1.0.dev8] — Phase 4

- Add per-user install, update, uninstall, status and recovery commands for
  PCManFM-Qt and Thunar, with selective IDs, dependency checks and dry runs.
- Record explicit ownership and checksums in separate XDG state manifests;
  refuse unmanaged collisions, independently edited entries and unsafe
  symlinked/read-only action files. Accept deliberate directory relocations,
  bind ownership to canonical targets, and refuse dangling symlinks,
  loops, Nix store directories and symlinks in the kit-owned state subtree.
- Merge Thunar entries by stable native unique ID, preserving unrelated
  XML elements, legacy actions, comments and the existing action order.
- Resolve local edits explicitly with selective forced updates, forced
  uninstall, or manifest-only unmanage. Keep unmanaged collisions and
  other safety checks protected even under force.
- Back up original bytes and modes before mutation; coordinate writers
  and recover interrupted transactions without overwriting independent edits.
- Keep generation independent for packaging and declarative configuration.

## [0.1.0.dev7] — Phase 3.3

- Register Append Images and two localized vertical/horizontal join actions.
- Use ImageMagick 7 with natural GUI filename ordering, input-order CLI,
  transparent padding, alignment, and timestamped PNG or explicit output.
- Decode only supported static rasters from bounded private snapshots,
  validate dimensions and publish the completed image without replacing
  existing paths. Reject animated and multi-page images.
- Map the native Thunar image/* file predicate to image-files; keep
  unsupported MIME combinations rejected.
- Add ImageMagick to the development shell, CI, and real image/argv tests.

Thunar generates fourteen logical actions (fifteen UCA entries); PCManFM-Qt
generates thirteen bundled actions (Duplicate remains skipped).

## [0.1.0.dev6] — Phase 3.2

- Add the registered Follow Symbolic Links helper: strict resolution, URI
  encoding and one typed FileManager1.ShowItems call through GLib gdbus.
- Reject empty, mixed, dangling and cyclic selections without revealing
  a subset; deduplicate targets while preserving their first occurrence.
- Enable both backends: ShowIfTrue for PCManFM-Qt menu visibility, and
  link-aware launch-time validation in Thunar. Allow the directory-link
  background explicitly for this non-modifying helper; preserve strict
  selection-only custom variants where representable.
- Add implicit registered-helper executable dependencies, gdbus in shell.nix,
  and shell, GLib and isolated D-Bus regression tests.

Thunar generates all twelve logical actions (thirteen UCA entries);
PCManFM-Qt generates eleven bundled actions (Duplicate remains skipped).

## [0.1.0.dev5] — Phase 3.1

- Implement the allowlisted Duplicate runtime helper and `run-helper` CLI
  with independent registered-helper signatures and implicit dispatcher
  dependency checks.
- Copy files, directories and literal symlinks into a private sibling staging
  directory; publish a complete copy with Linux
  `renameat2(RENAME_NOREPLACE)`, retrying collisions without overwrites.
- Default to local-time timestamped names (`YYYY-MM-DD.HH:MM:SS`), retain
  optional numbered naming, preserve common compound archive extensions,
  and disambiguate same-second copies with `-2`, `-3`, etc.
- Preserve ordinary modes and timestamps; reject special files, detected
  source mutations and filesystems without safe atomic publication.
- Enable Duplicate in Thunar using its selection working-directory contract
  and a defensive runtime guard. Do not enable the unrestricted bundled
  action in PCManFM-Qt; a file-only custom variant is supported.
- Test actual helper execution via UCA field expansion, collision races,
  metadata, symlinks, cleanup, and installed-wheel execution.

Thunar generates eleven logical actions (twelve UCA entries); PCManFM-Qt
continues to generate ten. Follow Symbolic Links and installation remain
planned.

## [0.1.0.dev4] — Phase 2.3

- Add Thunar 4.20.6 UCA XML generation with deterministic unique IDs,
  translations, exact count ranges, type and basename matching.
- Represent Meld's disjoint alternatives with two entries; reject unsupported
  or potentially overlapping match alternatives rather than weakening them.
- Implement inline POSIX shell guards for local URI schemes and executable
  dependencies, with explicit opt-in to guarded generation in the backend
  contract. Reports distinguish emitted guarded actions from skipped actions.
- Test real libxfce4util expansion and POSIX shell argument transport,
  including paths with unusual characters, and add a wheel smoke test.
- Document deployment limitations; no existing UCA configuration is merged
  or modified.

Ten direct actions generate eleven Thunar entries in one file. Two planned
helpers remain unsupported. PCManFM-Qt behavior and schema v1 are unchanged.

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
