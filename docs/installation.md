# Install and manage actions

Phase 4 adds opt-in per-user management. Generation is still independent:
`generate` does not inspect or change installed configuration, and remains
the appropriate command for packaging or declarative NixOS/Home Manager
configuration. The management commands never require sudo.

## Commands

Preview the default catalog, skipping incompatible actions and unavailable
executables:

```sh
fm-action-kit install --backend pcmanfm-qt --dry-run
fm-action-kit install --backend pcmanfm-qt
```

Install only selected actions:

```sh
fm-action-kit install --backend pcmanfm-qt --action meld --action vscode-diff
fm-action-kit install --backend thunar --action meld --action open-in-emacs
```

Close the file manager (including its background process if applicable)
before changing its configuration, especially Thunar, and reopen it
afterward. Do not edit the configuration concurrently.

- Whole-catalog installation reports and skips unsupported actions and those
  whose required executable files are not discoverable on the CLI's PATH
  (or at their declared absolute paths). If nothing is installable, it
  fails without writing action files.
- Explicit `--action` selections (repeatable) and `--strict` require all
  requested actions to be installable; otherwise no action files change.
- `--allow-missing-dependencies` permits missing executables, with warnings,
  but never permits unsupported matching or runtime behavior. This can
  be useful if the file manager has a different PATH than the terminal.
- The bundled Duplicate action is still deliberately unsupported by
  PCManFM-Qt. Runtime guards and native predicates are unchanged.
- `--catalog DIRECTORY` uses a custom catalog for installation or updating.
  Use only trusted catalogs; management does not execute catalog commands.
- Reinstalling an identical managed action is a no-op; installing a new
  definition with the same managed ID updates it.

Update or repair only previously managed actions (not every catalog entry):

```sh
fm-action-kit status --backend pcmanfm-qt
fm-action-kit update --backend pcmanfm-qt --dry-run
fm-action-kit update --backend pcmanfm-qt
fm-action-kit update --backend pcmanfm-qt --action meld
```

Updates fail if any requested managed ID is missing from the supplied
catalog, is incompatible, or has unavailable dependencies (unless
explicitly allowed). An update does not remove retired actions; uninstall
them explicitly. A missing managed file or XML entry can be recreated.
Status reports installed, missing, partial (some entries absent), or
modified. It reports only managed actions, and does not change state.

Uninstall does not need the original catalog or any action executables:

```sh
fm-action-kit uninstall --backend pcmanfm-qt --action meld --dry-run
fm-action-kit uninstall --backend pcmanfm-qt --action meld
fm-action-kit uninstall --backend pcmanfm-qt --all
```

Use `--action` (repeatable) or explicit `--all`. The latter removes only
actions owned by this kit for the selected backend. A missing entry is
untracked without deletion. An empty ownership manifest is retained; no
configuration directories are recursively removed.

### Resolve locally modified actions

If a user or the file manager's action editor changes a managed entry,
ordinary installation, update and uninstall refuse to overwrite it.
For Thunar this applies to individual tracked XML entries, not the whole
UCA document; one edited profile can block an operation on the logical
action. Choose explicitly how to resolve the conflict:

```sh
# Preview replacing local edits with the catalog definition.
fm-action-kit update --backend thunar --action meld --force --dry-run
fm-action-kit update --backend thunar --action meld --force

# Preview removing edited and unedited profiles of the managed action.
fm-action-kit uninstall --backend thunar --action meld --force --dry-run
fm-action-kit uninstall --backend thunar --action meld --force

# Alternatively, keep local configuration and relinquish ownership.
fm-action-kit unmanage --backend thunar --action meld --dry-run
fm-action-kit unmanage --backend thunar --action meld
```

- `update --force` requires an explicit, repeatable `--action` selection.
  It replaces or repairs the chosen logical actions using the supplied
  catalog, including all applicable native profiles. Unavailable
  dependencies and incompatible definitions still fail unless otherwise
  permitted by the ordinary update rules.
- `uninstall --force` requires `--action` or explicit `--all` and
  removes only already managed native entries, even those locally edited.
- Both force operations report the modified native IDs in the plan and
  back up the exact previous contents before writing. Force overrides
  **only** a checksum mismatch for an already tracked entry; it never
  adopts a collision, bypasses symlink or read-only checks, ignores
  invalid XML or manifests, or overrides an interrupted transaction.
  Force is not available for `install` or `recover`.
- `unmanage` accepts repeatable `--action` or explicit `--all`.
  It removes the ownership entries only, leaving native configuration
  exactly as it was, even if missing or not readable. It needs no catalog
  or executables. Only the old manifest is backed up because no action
  file is written. Reinstalling an action with the same native ID will
  be refused if the now-unmanaged entry still exists; move or remove it
  explicitly through the file manager after backing it up.
- A preview makes no changes and creates no backups. Keep the file manager
  closed during configuration changes to avoid concurrent writes.

## Locations and ownership

| Backend | Location |
| --- | --- |
| PCManFM-Qt | `$XDG_DATA_HOME/file-manager/actions/fm-action-kit-<id>.desktop` |
| Thunar | `$XDG_CONFIG_HOME/Thunar/uca.xml` |
| Both (separate backend state) | `$XDG_STATE_HOME/fm-action-kit/<backend>/` |

Unset, empty or relative XDG variables use the defaults `~/.local/share`,
`~/.config` and `~/.local/state`, respectively, per the
[XDG Base Directory Specification](https://specifications.freedesktop.org/basedir-spec/latest/).
Only per-user locations are considered. Directory symlinks to existing
directories are allowed for relocated configuration paths and the XDG state
base. The installer resolves these aliases once, reports the resolved
configuration directory, and operates on canonical paths. Dangling symlinks,
symlink loops, non-directory targets, parent traversal and Nix store
directories are refused. Individual action files (including Thunar's
`uca.xml`) and the kit-owned state subtree must not be symlinked.
Non-user-owned or hard-linked files, special files, and read-only files
that would have to be changed are refused. On NixOS, use the generator
for Home Manager-managed immutable files instead of modifying them.

The private state directory contains a versioned `manifest.json`
recording the backend, canonical absolute configuration directory, logical
action IDs, corresponding native identifiers, and SHA-256 checksums.
Changing the resolved configuration path (including by retargeting a
directory symlink) while reusing existing state is refused.
PCManFM-Qt checks exact desktop-file bytes; Thunar checks each managed
XML entry semantically (ignoring indentation between child elements and
attribute order). Ownership is never inferred from a file's name or a
Thunar unique ID. Even an identical unmanaged entry is a collision. There
is no automatic adoption: if a previously manually installed or unmanaged
action collides, move it aside or remove it through the file manager UI
after backing it up, then install with the kit. If a managed entry is
edited independently, ordinary update/uninstall refuse to overwrite it;
choose one of the conflict-resolution operations above, or restore its
previously installed content before using ordinary update/uninstall.

For Thunar, new entries are appended, existing managed entries are
replaced in place, and entries no longer present in a managed definition
are removed. Legacy entries without IDs, unrelated actions, unknown XML
elements and comments are preserved. Duplicate IDs, malformed XML,
and DTD/entity declarations are refused. Saving a changed UCA file may
alter XML serialization/whitespace; its original exact bytes are backed
up. The existing UCA file is retained even when the last managed action
is removed.

## Backups and recovery

Every operation that changes files stores private backups under
`$XDG_STATE_HOME/fm-action-kit/<backend>/backups/<UTC timestamp>-<random>/`.
`plan.json` identifies each file, previous and resulting checksums, and
permission bits; numbered `*.before` files contain the exact original
bytes of pre-existing files (including the previous ownership manifest).
An absent original is recorded as such. Backups are retained, including
after uninstall or recovery. Inspect before manually pruning backups;
never prune the backup referred to by a pending transaction.

A lock serializes kit writers for each backend, and a pending transaction
record is written before changing configuration. Individual file writes
are atomic on filesystems supporting Linux non-replacing rename; a
failed operation attempts to roll back. A process interruption may leave
the pending marker. Before doing anything else, inspect and recover:

```sh
fm-action-kit recover --backend thunar --dry-run
fm-action-kit recover --backend thunar
```

Recovery restores files still in the recorded post-operation state, skips
files already in their original state, and refuses to overwrite
independent modifications. Recovery also checks that the pending marker
can be removed before restoring any configuration files. If it cannot
recover, inspect the error and the backup together rather than removing
the marker. The backups also
allow manual restoration of previous configurations and their matching
manifest. Dry runs create no directories, files, locks or backups.
A failed non-dry-run operation may create its private state directory
or a backup even when no action file is changed.

This is not a general filesystem transaction or a backup system:
concurrent changes by other programs are not synchronized by the kit's
lock, and there is no guarantee against power loss or adversarial
filesystem races. Close the file manager before mutating its config.
Only regular file contents and permission bits are saved; ownership,
ACLs, extended attributes and timestamps are not reproduced. Reads
and generated configuration are bounded to 16 MiB per file.
