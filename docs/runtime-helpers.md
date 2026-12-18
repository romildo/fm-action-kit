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

## Duplicate file-manager integration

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

## Duplicate manual tests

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

## Follow Symbolic Links (Phase 3.2)

```sh
fm-action-kit run-helper follow-symlink -- "./link with spaces" "./another-link"
```

This helper requires one or more actual symbolic link objects. It follows
their complete chains, including relative links interpreted from the link's
parent, without lexically collapsing parent components across symlinks.
It rejects missing or dangling links, cycles, ordinary files and directories,
and invalid final components (root, dot or dot-dot). Trailing slashes on
input link names are stripped. If even one item is invalid, no D-Bus
request is sent. Repeated targets are deduplicated in first-occurrence order.

The helper sends one `org.freedesktop.FileManager1.ShowItems` request over the
session bus. It uses `gdbus call` with an explicitly typed array of strings
(`as`) containing percent-encoded local file URIs and an empty startup ID
(`s`), as defined by the [FileManager1 specification](https://wiki.freedesktop.org/Specifications/file-manager-interface/).
No shell interprets the paths. Non-UTF-8 filename bytes, spaces, quotes,
commas, percent signs and other special characters are URI-encoded.
The request asks the file manager to select targets in their parent
folders, not open the target files or directory contents.

The active session service determines which file manager handles the
request and how it handles multiple targets; it need not be the manager
from which the action was invoked. The helper requires GLib's `gdbus` on
PATH (included in the Nix development shell), a session bus and an
available FileManager1 provider. The dispatcher checks the program and
reports service errors or timeouts to stderr; it has no fallback that
opens target files. Success means that the service accepted the request,
not that its UI necessarily selected every item. No files are modified.
Resolution and reveal are not atomic against concurrent link or target
changes. A timeout does not guarantee that the service did not act.

### File-manager integration

The exact helper signature is one unprefixed `target.paths` reference
(or `selection.paths` for selection-only definitions) and local `symlinks`
clauses. The full effective selection is passed to the helper. Both
`fm-action-kit` and `gdbus` are implicit dependencies.

The bundled definition explicitly accepts selection and folder background.
A displayed folder can be reached through a directory symlink; revealing
its target is non-modifying and is intentionally permitted. This works only
if the file manager supplies the actual link path rather than its resolved
directory path. A normal directory background is never a valid link input.

PCManFM-Qt's `ShowIfTrue` runs a shell predicate over the expanded `%F`,
requiring every effective path to be a symbolic link; the helper repeats
validation at click time. The native count and local scheme constraints
and two `TryExec` checks also apply. A dangling link may appear in the menu
but fails at launch. The shell predicate may add a small menu-time cost.

Thunar's UCA format does not expose a link-object predicate. Enable all
six native type categories and check link kind at execution; non-links and
mixed selections are refused even if the menu item is visible. A valid
directory-link background can reveal its target.

For an explicitly **selection-only** custom definition, change
`contexts` to `[selection]`. Thunar verifies its selection working-directory
contract for a single effective item: the working directory must identify
the link's parent and not the link's directory target. Background
invocations through a directory link, including ambiguous aliases to the
current directory, are refused in that variant. PCManFM-Qt cannot
distinguish selection of one directory symlink from its folder background;
a custom selection-only definition needs `count: {min: 2}` to be
representable. Neither backend needs to distinguish the background when
there are multiple effective items.

### Manual tests

In an isolated temporary directory and a desktop session with an available
FileManager1 service, run:

```sh
testdir=$(mktemp -d)
cd "$testdir"
touch "target file.txt"
mkdir targets
ln -s "target file.txt" link1
ln -s link1 link2
ln -s targets link3
ln -s missing dangling
ln -s cycle cycle
fm-action-kit run-helper follow-symlink -- link2 link3
fm-action-kit run-helper follow-symlink -- link1 dangling
fm-action-kit run-helper follow-symlink -- cycle
```

The first request should reveal the file and directory, the second and
third should fail without sending a reveal request. Repeat from
Thunar with its generated action, including a mix of links and ordinary
files and a directory-link background. On PCManFM-Qt, verify the action
is shown only when all effective items are symlinks, including a single
link, two links and a folder background represented by a directory-link
path. A regular file or normal folder background must not show it. An automated private-bus test
uses a mock FileManager1 service, not the desktop session. GUI smoke tests
are still required.

## Append Images (Phase 3.3)

Both **Join Images Vertically** and **Join Images Horizontally** invoke the
same helper with `--order natural`. They match 2–128 local files with an
image MIME type in PCManFM-Qt and Thunar; the helper independently checks
the contents. ImageMagick 7 (`magick`) must be on the invoking process's PATH.

```sh
fm-action-kit run-helper append-images --direction vertical -- image1.png image2.png
fm-action-kit run-helper append-images --direction horizontal --align center \
    --background white --order natural --output joined.png -- image1.png image2.png
```

| Option | Meaning |
| --- | --- |
| `--direction vertical / horizontal` | Vertical (default) or horizontal layout |
| `--order input / natural` | CLI argument order (default) or case-insensitive natural basename ordering with deterministic spelling/path tie-breakers |
| `--align start / center / end` | Left/center/right for vertical; top/center/bottom for horizontal |
| `--background COLOR` | Padding color, transparent (`none`) by default; names, #RRGGBB or #RRGGBBAA |
| `--output FILE` | Explicit output path; otherwise use the shared input directory |

The automatic destination is a timestamped `joined-vertical.YYYY-MM-DD.HH:MM:SS.png`
or `joined-horizontal.YYYY-MM-DD.HH:MM:SS.png`, with `-2`, `-3`, etc. on
collision. All selected input path parents must identify the same directory
for automatic naming; input symlinks to regular files are read from their
targets, but the output is beside the selected links. Explicit output
supports inputs in different directories. Existing paths including
dangling symlinks are never replaced. An explicit collision fails rather
than silently renaming the requested output. The helper prints the created
absolute path to stdout on success.

Inputs are static PNG, JPEG, GIF, WebP, BMP and TIFF (subject to ImageMagick
build and system policy support). Animated and multi-page inputs, other
coders (such as SVG, PDF or scripts), non-regular or unreadable files,
corrupt images and unsupported formats are refused. ImageMagick honors
EXIF orientation, normalizes the color space to sRGB, strips metadata and
composes without resizing or cropping. PNG and lossless WebP preserve
alpha; JPEG requires an explicitly opaque padding/background color and
flattens alpha (quality 92). Original color profiles and other metadata
are not preserved. No spacing or margins are added beyond alignment
padding. A successful encode produces one image; expected output geometry
is checked before publication.

Input bytes are copied to a private mode-0700 staging directory on the
output filesystem using controlled names before any ImageMagick call.
The engine receives explicit raster decoder prefixes determined by
file signatures, not user filenames; the output coder and staging
filename are controlled as well. Filenames remain literal even with
percent signs, brackets, newlines, quotes or leading hyphens. The helper
enforces 128 inputs, 512 MiB aggregate input bytes, 32,768 pixels per
output dimension and a 100-megapixel canvas, with additional ImageMagick
memory/map/disk/thread limits and a 120-second processing budget.
These limits are conservative; system policy or the engine may reject
a smaller operation. This is not a security sandbox for hostile image
data; keep ImageMagick patched and respect its configured security policy.

After successful processing, a same-filesystem hard link atomically
publishes the complete image under a previously unused name. No replacing
rename or partial visible output fallback is used. Filesystems without
hard-link support fail safely. Staging files are removed on ordinary
success or failure; a forcibly killed process may leave hidden staging
files. This does not guarantee crash durability or an atomic snapshot of
concurrently changed source files.

### Manual checks

In a disposable directory with `magick` on PATH:

```sh
magick -size 200x100 xc:red image10.png
magick -size 100x200 xc:blue image2.png
fm-action-kit run-helper append-images --order natural -- image10.png image2.png
fm-action-kit run-helper append-images --direction horizontal --output joined.png -- image10.png image2.png
```

Expect a 200-by-300 timestamped vertical image (blue first, transparent
padding on the right) and a 300-by-200 horizontal image (red first,
transparent padding below it). Repeat the explicit output invocation:
it must fail without changing the output. Select the two input images in
each file manager and try both generated actions. A single image,
ordinary file mixed with images, or folder background must not match.
Unsupported or animated images with image MIME types may appear in the
menu but are refused at launch.
