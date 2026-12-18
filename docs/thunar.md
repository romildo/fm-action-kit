# Thunar custom actions (UCA)

The adapter targets Thunar 4.20.6 with libxfce4util 4.20.0. Its XML
representation and invocation behavior are based on upstream source, rather
than the DES-EMA specification. Actual desktop interaction still needs a
manual smoke test on the intended installation.

## Generation

```sh
fm-action-kit generate --backend thunar --output ./generated/thunar
```

This writes one `uca.xml` file with fourteen logical actions (fifteen entries).
Meld has two disjoint entries; Duplicate, Follow Symbolic Links and the two image-joining actions use
guarded runtime helpers. The output is deterministic and refuses to
overwrite any existing destination. The existing catalog YAML is unchanged.

For just the editors:

```sh
fm-action-kit generate --backend thunar --output ./generated/thunar-editors \
  --action open-in-emacs --action open-in-emacsclient --strict
```

`--strict` and explicit action lists require every requested action to be
emitted; implemented runtime checks are compatible, but still produce
warnings. Generation never executes catalog commands.

## Native UCA matching and argument transport

| Model feature | Thunar implementation |
| --- | --- |
| Effective selection and folder background | The provider uses a synthetic one-item directory selection for the background |
| Counts | Inclusive `<range>min-max</range>`; exact counts repeat the bound; unbounded maxima use the signed 32-bit integer limit |
| Files | All five non-directory MIME categories: audio, image, text, video, other |
| Directories | `<directories/>` |
| Images | `image/*` on files maps to `<image-files/>` |
| Any kind | All six categories, allowing mixed selections |
| Patterns | `<patterns>`; semicolon-separated GLib case-sensitive globs, OR per item, AND across items |
| Match alternatives | Separate entries only when type masks or count ranges prove them disjoint |
| First/all selected paths | `%f` / `%F` |
| First/all selected URIs | `%u` / `%U` (only the file scheme is supported by this adapter) |
| Effective directory / paths | `%f` / `%F`, including the synthetic background item |
| Translated name and description | Unqualified English fallback followed by `xml:lang` translations |
| Icon | `<icon>` |
| Stable ID | `fm-action-kit-<action-id>`; alternatives append `--1`, `--2`, etc. |

Thunar filters actions against the MIME category of each effective item.
For Meld, one entry enables all five file categories and another only
directories; a mixed selection satisfies neither entry. A multi-item
selection requires a plural placeholder in the command; the runtime guard
uses `%U` even if the underlying program has only singular arguments.
Descriptions are serialized as UCA metadata; their visibility depends on
Thunar's interface.

The following are intentionally unsupported: remote scheme lists,
arbitrary exact or wildcard MIME predicates (except `image/*` on files), link-object-only matching for direct commands,
the current containing directory reference, selection-only directory
restrictions for direct commands, background-only restrictions, overlapping alternatives, and
patterns whose semantics cannot be preserved (semicolon, surrounding ASCII
whitespace, negation or bracket glob syntax). Link-to-directory
classification follows Thunar's reported MIME category.

## Runtime checks

UCA has no native `TryExec` feature, and its path-availability check uses
`g_file_get_path()`, not an exact URI scheme test. The generated shell
command therefore:

1. Requires at least one effective URI and verifies that every such URI
   starts with the `file:` scheme, before launching the command.
2. Verifies each required executable (the program itself plus any explicit
   dependencies), using absolute paths or a search of the invoking shell's
   PATH for executable files rather than shell builtins or functions.
3. Uses `exec` with the original command arguments. Literal argument
   fragments are shell-quoted, literal percent characters are escaped, and
   native placeholders are left unquoted because libxfce4util quotes each
   substituted argument itself.

The general scheme and executable guards are embedded in UCA XML. The
Duplicate action additionally calls the installed `fm-action-kit` dispatcher
and verifies that Thunar launched it from the selected item's parent rather
than from the folder background. Ambiguous aliases to the current directory
are refused. See [Runtime helpers](runtime-helpers.md) for the context
contract and limitations. Follow Symbolic Links adds all-item link-object
validation and an implicit `gdbus` dependency. Its bundled definition intentionally allows a
directory-link background, while normal directories are refused. For custom
selection-only versions, the same context guard is applied to a single link.
The other direct actions require no installed project runtime.
They only prevent execution, not menu visibility. An unavailable dependency
can therefore leave a visible action that fails on click. Failures produce
a diagnostic on standard error and a nonzero exit status (127 for missing
executables); a graphical error notification is not guaranteed. Checks
are advisory with respect to concurrent filesystem/PATH changes. No privilege escalation is introduced.

Thunar expands deprecated field codes first, then uses libxfce4util's
desktop-field-code expansion and invokes the Bourne shell. This adapter
does not use deprecated codes; each literal percent is doubled so that
it survives the two passes. The generated command does not interpolate
unquoted selection or catalog data into the shell.

## Manual desktop testing

The real user configuration is normally
`${XDG_CONFIG_HOME:-$HOME/.config}/Thunar/uca.xml`. Generation is not an
installer. Do **not** replace that file if there are already custom actions.
Phase 4 provides a separate [installer](installation.md) that merges
managed entries without replacing unmanaged actions.

For a first smoke test use a disposable user or test desktop session with
no existing UCA configuration. Close Thunar in that session before copying
the generated XML to its configuration directory; reopen it and inspect
**Edit → Configure custom actions**. Avoid changing a live configuration
or starting a second Thunar instance against an existing session's D-Bus
service. Thunar's editor may rewrite only the active locale's labels when
saving actions, so keep the generated XML as the source of truth.

Suggested checks:

- One and several regular files: Emacs and Emacs Client are available.
- Single directory and directory background: terminals, disk usage, both
  Emacs launchers. The Emacs Client action creates a new graphical frame.
- Multiple directories: both Emacs launchers; Meld on two or three.
- Two or three files (including distinct MIME categories): Meld; two files:
  VS Code diff. Neither comparison appears on the directory background.
- Mixed files and directories: Emacs actions appear; Meld and VS Code diff
  do not.
- File paths containing spaces, apostrophes, Unicode and percent characters
  are passed as distinct arguments.
- Duplicate a single file, directory and dangling symbolic link. A folder
  background click must be refused even if Duplicate is visible, and a
  multi-item selection must not show Duplicate.
- Select two or more images: the two Join Images actions should appear.
  A non-image mixed selection and a single image must not match. Select
  images of different dimensions and verify padding and filename order.
- Select multiple links to existing targets; verify Follow Symbolic Links
  reveals those targets. A mixed selection, dangling link, circular link,
  or normal folder background must not make a reveal request, even if the
  action is visible. A directory-link background can reveal its target.
- An unavailable executable: the menu may still show an action but clicking
  it must not launch anything. Remote items without paths are filtered by
  Thunar; a non-file URI with an available path must be refused at launch.

## Source references

- [Thunar 4.20.6 UCA model](https://github.com/xfce-mirror/thunar/blob/thunar-4.20.6/plugins/thunar-uca/thunar-uca-model.c):
  `thunar_uca_model_match`, `types_from_mime_type`,
  `thunar_uca_model_parse_argv`, XML parser, and multiple-selection detection.
- [Thunar 4.20.6 UCA provider](https://github.com/xfce-mirror/thunar/blob/thunar-4.20.6/plugins/thunar-uca/thunar-uca-provider.c):
  folder menu synthetic selection and invocation.
- [libxfce4util 4.20.0 misc utilities](https://github.com/xfce-mirror/libxfce4util/blob/libxfce4util-4.20.0/libxfce4util/xfce-miscutils.c):
  `xfce_expand_desktop_entry_field_codes`.
- [libxfce4util 4.20.0 string utilities](https://github.com/xfce-mirror/libxfce4util/blob/libxfce4util-4.20.0/libxfce4util/xfce-string.c):
  `xfce_g_string_append_quoted` delegates to GLib's `g_shell_quote`.

The automated tests use XML parsing, source-derived matching oracles and
actual POSIX shell execution of harmless temporary fixture programs.
When libxfce4util is available (including the development shell and CI),
the same command tests exercise its real field-code expansion. These
are not a full Thunar GUI integration test.
