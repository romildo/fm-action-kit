# Runtime helpers

Phase 3.1 introduces a packaged, allowlisted command dispatcher. Running
the dispatcher does not load a catalog or execute arbitrary helper names
as programs. Catalog generation does not call the helper or modify the
filesystem except to create explicitly requested output artifacts.

## Duplicate

```sh
fm-action-kit run-helper duplicate -- "/path/to/report.tar.gz"
```

The command prints the path of the created copy on success and exits zero.
It reports an error on standard error and exits nonzero on failure. Supply
exactly one path; use `--` before it to safely handle leading hyphens.
Timestamp naming is the default for both the CLI and generated file-manager
actions. To explicitly choose numbered naming, run:

```sh
fm-action-kit run-helper duplicate --naming numbered -- "/path/to/report.tar.gz"
```

Both naming modes preserve the ordinary last extension or a recognized
compound archive extension. Some examples (using an illustrative local time):

| Source | Default timestamp name | Optional numbered name |
| --- | --- | --- |
| `report.tar.gz` | `report.2026-12-18.11:30:45.tar.gz` | `report-copy1.tar.gz` |
| `report.v2.pdf` | `report.v2.2026-12-18.11:30:45.pdf` | `report.v2-copy1.pdf` |
| `.bash_history` | `.bash_history.2026-12-18.11:30:45` | `.bash_history-copy1` |
| `project.v1/` (directory) | `project.v1.2026-12-18.11:30:45/` | `project.v1-copy1/` |
| `link.txt` (symbolic link) | `link.2026-12-18.11:30:45.txt` | `link-copy1.txt` |

The timestamp uses the invoking process's local time zone (including any
`TZ` setting), in `YYYY-MM-DD.HH:MM:SS` format, equivalent to
`date +%F.%T`. It is captured once before staging the copy. If the name
already exists, try `-2`, `-3`, etc., before the extension, without
changing the original timestamp. This also covers repeated local times
during clock adjustments. Colons are valid Linux filename characters but
are not accepted by every mounted filesystem or other operating systems;
use `--naming numbered` where timestamp names are not supported.

For files and symbolic links, recognized compound suffixes are
`.tar.<compression>` and `.cpio.<compression>`, where compression is
one of `gz`, `bz2`, `xz`, `zst`, `Z`, `lz`, `lzma`, `lzo`, or
`lz4`. Recognition is case-insensitive and original case is preserved.
Otherwise only the last suffix is preserved (unless the name is a
single-component dotfile). Directories use their complete name. Every
occupied name is skipped, including a dangling symlink or an existing
directory. Existing copies are never overwritten, merged, removed, or
renamed. The original object is not renamed or deleted.

Regular file data, directory structure, ordinary permission bits and
access/modification timestamps are copied. Symbolic links (including links
to directories, dangling links, and cyclic links) preserve their literal
link text, not the target contents. The directory-only suffix convention
uses the actual link object type, not the target type.

New copies are owned by the invoking user, with the destination filesystem's
group rules. Ownership, ACLs, extended attributes, setuid/setgid/sticky bits,
hard-link topology, sparse allocation, and filesystem-specific metadata
are **not** replicated. Reading a source can update its access time.
The helper is not an archival backup utility.

Root, dot and dot-dot as the final path component, and special objects
such as sockets, FIFOs or devices (also inside a copied directory) are
refused. The final path component is not resolved through symlinks;
trailing slashes are stripped. Parent components are resolved by the
filesystem, not lexically normalized across symlinks.

### Publication and failure behavior

The complete copy is built in a private, randomly named
`.fm-action-kit-*` sibling staging directory (mode 0700, subject to umask).
File and directory opens use non-following, descriptor-relative operations.
Detected changes to source object identities or metadata abort the copy.
Once ready, the completed copy is renamed to its candidate destination using
Linux [`renameat2(RENAME_NOREPLACE)`](https://man7.org/linux/man-pages/man2/rename.2.html).
If a competing process claims that destination, the helper tries the next
collision discriminator with the same atomic operation. No initial existence check is used
as the authority for publication. Filesystems or C libraries without this
operation fail safely; there is no replacing-rename fallback.

Ordinary failures clean up the private staging tree, including read-only
copied directories. If the process is forcibly killed or cleanup itself
fails, a private staging directory may remain; the user should inspect it
before considering removal. A cleanup failure **after** successful rename
can report failure even though a complete copy was already published.
Atomic publication is not a guarantee of crash durability (`fsync` is
not performed), a coherent snapshot of a changing source tree, protection
against a malicious same-user writer, or support for all mounted filesystems.

## File-manager integration

The registry recognizes exactly the `duplicate` helper signature with
one unprefixed `selection.path` argument, a count of one, selection-only
context, and only the file scheme. The generated command transports
all effective items to the dispatcher instead of silently taking the
first; the CLI refuses more than one argument. The dispatcher must be
available on the file manager's PATH. Explicit `requires.executables`
are checked along with the implicit dispatcher dependency.

### Thunar

```sh
fm-action-kit generate --backend thunar \
  --output ./generated/thunar-duplicate --action duplicate --strict
```

Thunar 4.20.6's
[UCA provider](https://github.com/xfce-mirror/thunar/blob/thunar-4.20.6/plugins/thunar-uca/thunar-uca-provider.c)
sets the child working directory to the first selected item's parent for
selection-menu actions, but to the item itself for folder-menu actions.
Using that source-verified distinction, the generated command includes
`--selection-parent-cwd`. The helper verifies that its actual working
directory identifies the item's parent, not the source directory (or a
symlink/mount alias resolving to that directory). A background invocation
fails even though its menu item may be visible. Ambiguous selected links
to the current directory are conservatively refused; the direct CLI
without this option can still duplicate the link object. Invocations
with an unexpected working directory are also refused.

As with the existing scheme/dependency checks, the runtime guard is reported
as a warning, not silently classified as native menu filtering. A GUI
notification of stderr is not guaranteed. This guard is specific to the
registered helper; arbitrary direct commands do not acquire selection-only
support. On another Thunar version, retest its working-directory contract
before relying on the action.

### PCManFM-Qt

In libfm-qt 2.4.0 the
[selection menu](https://github.com/lxqt/libfm-qt/blob/2.4.0/src/filemenu.cpp)
and [folder menu](https://github.com/lxqt/libfm-qt/blob/2.4.0/src/foldermenu.cpp)
launch the same profile with an effective file list. The
[profile launcher](https://github.com/lxqt/libfm-qt/blob/2.4.0/src/customactions/fileactionprofile.cpp)
does not specify a distinct child working directory for the two contexts.
The unrestricted bundled Duplicate action is therefore still skipped:
do not allow an operation on the displayed folder by inadvertently
interpreting its background as a selection.

An explicitly **file-only** version can be generated because its native
kind predicate excludes the folder background. For example, copy
`actions/files/duplicate.yaml` into a separate custom catalog and change
`kind: any` to `kind: files` (and optionally rename its ID and display
name to distinguish it). Generate that catalog via `--catalog` and
`--backend pcmanfm-qt`. Its command uses the same registered helper and
the backend's native count/scheme/type filters, without the Thunar-specific
working-directory check. The bundled definition is not silently narrowed.

## Manual tests

Use a temporary test directory. In a development shell:

```sh
mkdir -p /tmp/fmak-duplicate-test
cd /tmp/fmak-duplicate-test
printf 'original\n' > 'sample file.tar.gz'
fm-action-kit run-helper duplicate -- 'sample file.tar.gz'
fm-action-kit run-helper duplicate --naming numbered -- 'sample file.tar.gz'
fm-action-kit run-helper duplicate --naming numbered -- 'sample file.tar.gz'
ln -s missing dangling
fm-action-kit run-helper duplicate -- dangling
ls -l
```

Expect a timestamped `sample file.YYYY-MM-DD.HH:MM:SS.tar.gz`,
`sample file-copy1.tar.gz`, `sample file-copy2.tar.gz` and a timestamped
dangling link pointing to `missing`, without changes to the original data.
Repeated default copies in the same second get distinct names, for example
`sample file.2026-12-18.11:30:45-2.tar.gz`.
Repeat with a directory containing a file, nested directory and symlink.
Create a FIFO with `mkfifo`; attempting to duplicate it must fail without
publishing a copy. Verify concurrently invoked copies have distinct names.

For Thunar, use the isolated configuration procedure in
[Thunar generation](thunar.md); the file manager must inherit a PATH
containing the installed project command. A `nix-shell` in a separate
terminal does not alter an already-running file manager's environment.
Select one file and one directory separately and check that each duplicates.
Click Duplicate from the folder background and confirm that no copy is
created. Check a dangling link if it is exposed by Thunar, and verify that
a two-item selection does not offer the action. Do not replace an existing
`uca.xml` just to test this generated entry.

Follow Symbolic Links and Append Images are planned for subsequent
Phase 3 increments.
