# Release readiness review — Phase 5.1

This review concerns the merged Phase 4 implementation and its Phase 5.1
corrections. It is a code and automated-test review, not certification of
particular desktop sessions or distributions.

## Architecture assessment

Keep the existing separation of responsibilities. No schema redesign,
new backend, or general-purpose shell scripting facility is needed for 0.1.0.

| Layer | Contract reviewed |
| --- | --- |
| Catalog | Strict YAML and JSON Schema checks, cross-field requirements, immutable normalized model and unique action IDs. |
| Backends | Capability checks before rendering; reject unrepresentable semantics rather than silently broadening matches. Distinguish native conditions, runtime guards and presentation-only warnings. |
| Serialization | Keep argument vectors distinct from field-code expansion and from the surrounding DES-EMA keyfile or UCA XML syntax. |
| Helpers | Allowlisted dispatcher and helper-specific invocation contracts; validate actual inputs and publish completed outputs without replacing existing paths. |
| Management | Separate ownership manifests from generated artifacts; preserve unmanaged entries and reject independent local edits by default; explicit conflict resolution, backup and recovery. |
| Distribution | The checkout and installed package should expose the same catalog and schema. Generation remains independent of per-user installation. |

## Confirmed defects corrected

| Area | Previous behavior | Correction |
| --- | --- | --- |
| Catalog parsing | Invalid implicit YAML dates or excessively large integers could raise an uncaught scalar-constructor exception. | Convert failures to catalog diagnostics and continue aggregating errors from other definitions. |
| Unicode | Lone surrogates and XML-forbidden U+FFFE/U+FFFF could pass validation. | Reject before backend rendering; retain ordinary Unicode, including supplementary characters. |
| Append Images | Resolving a circular parent symlink could raise a traceback on Python 3.11/3.12. | Report an invalid directory through the normal helper diagnostic. |
| Recovery | A read-only pending record could be discovered only after restoring configuration files. | Preflight clearing the marker, including in a dry run. |
| Thunar | An empty effective URI expansion could bypass the file-scheme guard. | Require at least one URI before validating all URI schemes and launching anything. |

The changes have focused regression tests. The Thunar change updates the
generated command text, not the stable entry IDs or YAML schema. Existing
unmodified managed Thunar actions can be refreshed with `update`.
Independently modified actions still require explicit conflict resolution
as described in [installation and management](installation.md).

## Accepted limitations to verify on the desktop

- PCManFM-Qt targets libfm-qt 2.4.0. Tooltip metadata is serialized but not
  displayed; the general Duplicate action is intentionally skipped because
  the backend cannot reliably distinguish a selected directory from the
  current folder background. A file-only custom Duplicate action is supported.
- Thunar targets 4.20.6. Some conditions are enforced at launch only:
  dependency presence, exact local scheme, and helper-specific context or
  link checks. An action may therefore remain visible even if execution
  must be refused. Native source behavior and actual desktop behavior
  must not be conflated.
- Revealing symbolic link targets uses the active FileManager1 D-Bus
  service. Which file manager handles the request is session-dependent.
- Duplicate, Append Images and the installer deliberately refuse
  unsupported filesystem operations. The installer is not a general
  transaction system: it does not synchronize external writers, guarantee
  power-loss recovery, or preserve all filesystem metadata.
- External commands and ImageMagick decoders are dependencies, not
  sandboxed by the kit. Tests cannot establish their security or behavior
  on every distribution.

See the detailed backend and runtime contracts in
[PCManFM-Qt](pcmanfm-qt.md), [Thunar](thunar.md),
[runtime helpers](runtime-helpers.md), and [installation](installation.md).

## Remaining gates before 0.1.0

### Phase 5.2 — Desktop integration

Use the [desktop integration protocol](desktop-testing.md) and complete
a separate [results template](desktop-test-results.md) for each session.

Use a disposable local test directory and, where possible, a dedicated
configuration/session. Record file manager, library, desktop/session and
application versions. Run the backend-specific manual checks and runtime
helper smoke tests in the linked documentation, covering:

- File, directory and mixed selections; directory backgrounds; selection
  counts and menu visibility; missing dependencies and non-file locations.
- Paths with spaces, apostrophes, Unicode and percent signs, passed without
  losing argument boundaries.
- Editor, terminal, comparison and disk-usage actions; Emacs Client's
  new graphical frame.
- Copy naming, non-overwrite behavior, symbolic link reveal, and vertical
  and horizontal image joining.
- Managed install, update, status, local-edit conflicts, unmanage and
  uninstall, while retaining pre-existing actions. Include a deliberately
  relocated configuration directory and a read-only configuration.

Distinguish a genuinely unexpected result from a documented backend
limitation. Do not record untested combinations as passing.

### Phase 5.3 — Packaging and documentation

Verify clean wheel and source distribution installations outside the
checkout; included catalog/schema resources; runtime dependencies;
NixOS development shell instructions; and supported Python versions.
Complete user-facing release instructions and review all known
limitations. Keep system-wide declarative packaging and new backends
outside this initial release unless explicitly agreed.

### Phase 5.4 — Release

After desktop and packaging acceptance, finalize the version and
changelog, verify CI on the final tree, and prepare the release artifacts.
Tagging and publication follow explicit project-owner approval.
