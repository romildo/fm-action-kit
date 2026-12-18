# PCManFM-Qt generation

Phase 2.2 implements a DES-EMA exporter specifically for PCManFM-Qt and
libfm-qt 2.4.0. It does not claim that the same generated files have identical
semantics in other DES-EMA implementations. The adapter consumes the same
normalized model as future backends and does not need Qt or GLib at generation
time.

## Generate

```sh
fm-action-kit generate --backend pcmanfm-qt --output ./generated/pcmanfm-qt
```

Use `--action ID` repeatedly to select actions, `--catalog PATH` for your own
catalog, and `--strict` to reject a whole-catalog export if any action is
incompatible. Explicitly selected actions are always treated strictly.
The command writes individual `fm-action-kit-ID.desktop` files. Diagnostics
are sent to standard error, including skipped actions and optional
presentation warnings.

Generation never executes a catalog command, writes into an implicit
installation location, or overwrites an existing destination. Pass a new
output directory for repeated runs. All destination collisions are checked
before writing; unexpected I/O failures can leave partial output and are
reported. For Phase 4 installation and ownership tracking, see
[installation and management](installation.md).

## Bundled catalog

| Action | Native output |
| --- | --- |
| Meld | Two or three files, or two or three directories |
| VS Code diff | Exactly two files |
| Emacs | One or more files or directories, mixed selections, or current directory background |
| Emacs Client | Same matching, new graphical frame in an Emacs server |
| foot, GNOME Terminal, QTerminal, Terminology, Xfce Terminal | One directory or current directory background |
| Disk Usage (Filelight) | One directory or current directory background |
| Duplicate | Skipped: unrestricted selection-only context cannot be observed |
| Follow Symbolic Links | Guarded: one or more symbolic links, including a directory-link background |
| Join Images Vertically / Horizontally | 2–128 local files with image/* MIME type; require magick |

All bundled actions restrict schemes to `file;`. Each generated direct action
checks its required executable using `TryExec`. Its visibility therefore also
depends on the application's availability in PCManFM-Qt's environment.

### Emacs launchers

Both actions use the Phase 2.2.1 `target.paths` reference. In the folder
background, libfm-qt passes the displayed directory as its sole effective
item, so the same plural field code works in either context.

```ini
# Open in Emacs
Exec=emacs -- %F

# Open in Emacs Client
Exec=emacsclient --no-wait --create-frame --alternate-editor= %F
```

The first starts a separate Emacs process. The client requests a new
graphical frame in an existing server, returns without waiting for editing
to finish, and starts an Emacs daemon if it cannot find the default server.
The client action checks both `emacsclient` and `emacs` with independent
`TryExec` conditions. Graphical launching requires a usable display and
GUI-capable Emacs build; the two checks only verify executable availability,
not server or display readiness.

See the GNU Emacs manual sections on
[command-line arguments](https://www.gnu.org/software/emacs/manual/html_node/emacs/Emacs-Invocation.html)
and [emacsclient options](https://www.gnu.org/software/emacs/manual/html_node/emacs/emacsclient-Options.html).

## Native semantics and limits

The adapter targets behavior verified in the libfm-qt 2.4.0 source:

- A main-entry condition is ANDed with a matching profile; profiles are
  alternatives. A count condition accepts one comparison, so bounded ranges
  share a common main-entry bound when possible. Otherwise exact counts
  may be enumerated, with a limit of 256 profiles. This preserves both
  bounds of Meld's two-to-three-item range without enumerating counts.
- Positive MIME, basename and scheme rules are ORed between rules that
  each match the entire selection. That differs from the model's per-item
  OR semantics, so heterogeneous multi-item positive lists are rejected.
- `all/allfiles` uses libfm-qt's non-directory classification.
  `all/all;!all/allfiles;` is the corresponding all-directories condition,
  including items classified as directories by libfm-qt. Explicit symbolic
  link matching is not available as a native MIME predicate. The adapter uses separate profiles for
  files and directories when both are alternatives.
- Both selection and background menus check `TargetContext`.
  The background is represented by the current directory as one effective
  item. `target.paths` expands through `%F` in both contexts.
  `TargetLocation` is emitted as metadata, not relied upon as an
  independent menu discriminator. Selection-only conditions that would also
  match the background, and background-only actions, are rejected.
- The adapter emits `%f` and `%F` for local paths; libfm-qt quotes each
  resulting path before GLib parses the command line. Literal arguments
  escape percent codes and are quoted separately. A literal prefix can
  adjoin a singular field code without splitting the resulting argument.
  `%O` forces one execution when needed. No shell wrapper is introduced.
- URI references and current-directory references distinct from the effective
  item are not supported. Exact symbolic link predicates for arbitrary commands, negated model
  patterns and bracket glob expressions are likewise rejected. For a
  registered link-aware helper, `ShowIfTrue` checks every effective path
  at menu time and the helper revalidates at execution. The bundled Follow
  Symbolic Links definition permits both selection and directory-link
  background explicitly; a custom selection-only variant must require
  multiple items. See [Runtime helpers](runtime-helpers.md). Registered
  helper invocations can be rendered when their predicates are representable;
  for example, a custom file-only Duplicate definition is safe, but the
  bundled unrestricted one is not. At most two independent executable checks can be represented
  by the root and profile `TryExec` conditions.
- English is the unqualified name and description; other locales are
  emitted as localized keys. Descriptions are stored in `Tooltip`, but
  libfm-qt 2.4.0 does not display them in the menus. A warning records this.
  Theme icons are supported; path-like icon values are omitted with a warning.

Source references (tag 2.4.0):

- [Conditions](https://github.com/lxqt/libfm-qt/blob/2.4.0/src/customactions/fileactioncondition.cpp)
- [Field-code expansion](https://github.com/lxqt/libfm-qt/blob/2.4.0/src/customactions/fileaction.cpp)
- [Profile launch](https://github.com/lxqt/libfm-qt/blob/2.4.0/src/customactions/fileactionprofile.cpp)
- [Selection menu](https://github.com/lxqt/libfm-qt/blob/2.4.0/src/filemenu.cpp)
- [Folder menu](https://github.com/lxqt/libfm-qt/blob/2.4.0/src/foldermenu.cpp)
- [Menu action](https://github.com/lxqt/libfm-qt/blob/2.4.0/src/customaction_p.h)

## Verification on a desktop

Unit tests verify generated syntax, model-derived predicates and command
expansion with GLib's actual GKeyFile and shell-argument functions when the
GLib shared library is available. The Nix development shell supplies its
explicit library path for these tests. They do not run PCManFM-Qt itself. The
following desktop checks remain necessary before a stable release.

For a manual test, generate into a fresh directory, inspect the files, and
copy only the actions you want to the user custom-action directory
(`${XDG_DATA_HOME:-$HOME/.local/share}/file-manager/actions`). Avoid replacing
existing files; use the generated names to distinguish this catalog from
legacy actions. Restart PCManFM-Qt if its action cache does not refresh.
Remove only the generated files when the test is complete.

- Select one, two, three and four files; Meld should appear only for two
  and three, and VS Code only for two.
- Repeat for directories: Meld should appear for two and three; VS Code
  should not appear. Neither should appear for mixed file/directory selections.
- Open each terminal and Filelight from one selected directory and from the
  folder background. Both should use the intended directory.
- Open each Emacs action from a single file, multiple files, multiple
  directories, a mixed selection, and a directory background. Verify all
  files and directory buffers are visited in a single invocation.
- With an Emacs server running, confirm Emacs Client creates a new
  graphical frame in that server. If no default server is running, starting
  the client should start a daemon and create a frame. Avoid stopping any
  existing editing session just to test the daemon-start case.
- Check a local filename containing spaces, Unicode, apostrophes, a percent
  sign, or a leading hyphen. Paths must stay intact at invocation.
- Select two or more local images; both Join Images actions should appear.
  Verify that a single image, directory background or mixed image/non-image
  selection fails matching and that output is timestamped and naturally ordered.
- Select one or more symbolic links; Follow Symbolic Links should appear
  only when all effective items are links. Try a link to a directory, a
  regular file mixed with links, an ordinary folder background, and a
  directory-link background. The latter is allowed if the manager retains
  the link path. Dangling and cyclic links fail at execution.
- Verify that these local-only actions do not appear on a non-file scheme
  such as Trash or SFTP, and that unavailable executables hide their actions.
- Verify labels and icons with English and Brazilian Portuguese locales.

Existing custom actions are independent and might produce duplicate menu
labels during testing.
