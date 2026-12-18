# Phase 5.2 — Desktop integration test protocol

This is a manual acceptance procedure for the Phase 5.1 implementation,
not a report of successful GUI testing. Run it once per file manager.
Use the [results template](desktop-test-results.md) to record observed
results, including version differences and unavailable applications.

## 1. Prepare a safe test session

Use a disposable desktop user/session with PCManFM-Qt or Thunar and a
writable configuration, preferably not the regular user profile.
Do not overwrite an existing `uca.xml`, use sudo, or stop an Emacs
server containing real editing buffers. If a separate account is
impractical, test existing managed actions only after inspecting
`status` and a dry-run update, retaining the kit's backups.

From the repository checkout inside `nix-shell` (or an installed
development environment):

```sh
fm-action-kit --version
fm-action-kit validate
FIXTURES=$(python tests/desktop/prepare.py)
printf '%s\n' "$FIXTURES"
```

This creates a fresh private temporary directory (mode 0700) with:

| Folder/file | Purpose |
| --- | --- |
| `selection/` | Four text files (including `-café's 100%.txt`) and four directories, each containing a different text file. |
| `images/` | `image2.png` (red, 300×200), `image10.png` (blue, 200×300), and one text file. |
| `links/` | Two links to the same file, another file link, a directory link, a dangling link, a self-referential link, and a regular file. |
| `copies/` | A compound-extension filename (plain test data), a nested directory with a relative symlink, and a dangling link. |
| `probes/` | A custom YAML catalog with two harmless diagnostic actions. |
| `argv.jsonl` | Initially empty log of probe arguments and working directory. |

Setup does not install actions, start applications, or change XDG
configuration. Keep the fixture directory until tests and cleanup are
complete; a fresh invocation creates a different path.

Record file manager and library versions from the application's About
dialog or distribution package metadata, distribution, desktop/session,
and locale. Record the executables present in the environment:

```sh
for exe in fm-action-kit meld code emacs emacsclient filelight foot \
    gnome-terminal qterminal terminology xfce4-terminal gdbus magick; do
    printf '%s: ' "$exe"
    command -v "$exe" || printf 'unavailable\n'
done
```

**PATH matters:** a Nix development shell in a terminal does not change the
environment of an existing file manager or D-Bus-activated process.
In the disposable session, arrange for the actual file manager process
to inherit a PATH containing the project command and application
dependencies (or use a persistent installed command). A second invocation
can reuse an already-running instance. Verify helper availability before
interpreting a missing action as a defect. Do not terminate a live
desktop's file manager just to force a new process.

## 2. Install in the disposable session

For each backend, substitute its ID below and close that session's
file manager before configuration writes:

```sh
backend=pcmanfm-qt    # or thunar
fm-action-kit install --backend "$backend" --dry-run
fm-action-kit install --backend "$backend"
fm-action-kit install --backend "$backend" --catalog "$FIXTURES/probes" \
    --allow-missing-dependencies --dry-run
fm-action-kit install --backend "$backend" --catalog "$FIXTURES/probes" \
    --allow-missing-dependencies
fm-action-kit status --backend "$backend"
```

A complete catalog with all dependencies produces 13 managed logical
actions for PCManFM-Qt (Duplicate skipped) or 14 for Thunar (15 UCA
entries, because Meld is split). The two probes are additional actions;
missing dependencies in the bundled catalog may reduce installed counts.
The missing dependency in the probe catalog is intentional; do not use
the override to ignore missing application dependencies indiscriminately.

Reopen the manager and navigate to the fixture root. If legacy actions
with the same labels exist, distinguish the kit's entries by their
native IDs. Probes have distinctive labels.

## 3. Menu matching and application launches

Test with the relevant programs installed. Record missing programs as
unavailable rather than as a passing application-launch test. A check
with a hidden action is performed by inspecting the menu, not attempting
to launch it.

| ID | Selection or background | Expected in both managers |
| --- | --- | --- |
| M01 | One text file | Neither comparison action; both Emacs actions. |
| M02 | Two text files | Meld, VS Code diff, both Emacs actions. Launch both comparisons and inspect the two filenames. |
| M03 | Three text files | Meld and both Emacs actions; no VS Code diff. Launch Meld and inspect all three. |
| M04 | Four text files | Both Emacs actions; neither comparison action. |
| M05 | One directory | Installed terminals, Filelight and both Emacs actions; no comparison. |
| M06 | Two and three directories | Meld and Emacs actions; no VS Code diff, terminals or Filelight. Launch Meld with differing contents. |
| M07 | Four directories | Both Emacs actions; neither comparison, terminals nor Filelight. |
| M08 | One directory plus one or more files | Both Emacs actions; neither comparison, terminals nor Filelight. |
| M09 | Background inside `selection/dir-a` | Installed terminals, Filelight and both Emacs actions; neither comparison. |
| M10 | Launch each available terminal and Filelight in M05 and M09 | Terminal `pwd` and Filelight path match the intended directory, not its parent. |
| M11 | Launch both editors in M01, M02, M06, M08 and M09 | Each selected file or directory is visited. Emacs is a new process; Emacs Client creates a new graphical frame in a running server. |
| M12 | Emacs Client when no default server is running | Starts a daemon and opens a graphical frame. Only test in the disposable session; never stop a real editing server. |
| M13 | English and Brazilian Portuguese locale | Appropriate names and theme icons where available. Test by launching a genuinely new process/session in the chosen locale. |

These checks cover the comparison, editor, disk-usage and five terminal
definitions. Extra entries due to the link and Duplicate guards are
covered separately below.

## 4. Argument, missing-dependency and scheme probes

Use the action **FMAK test: record arguments**. For each successful click,
inspect the latest line of the log after the process finishes:

```sh
tail -n 1 "$FIXTURES/argv.jsonl" | python -m json.tool
```

| ID | Test | Expected |
| --- | --- | --- |
| A01 | Select only `-café's 100%.txt` | Exactly one new record. First argument `desktop-test-argv`, second `literal: 100% café's value`, third the complete absolute filename. |
| A02 | Select that file and `a.txt` | One record with both distinct absolute path arguments (selection order is manager-dependent). |
| A03 | Select a file and a directory | One record with both paths. |
| A04 | Background inside `selection/dir-a` | One record, one effective directory path. Record cwd too; the expected path argument is independent of cwd. |
| A05 | Missing dependency probe | PCManFM-Qt: action hidden by TryExec. Thunar: action may appear, but clicking must not append a record. Compare log length before/after. |
| A06 | Non-file location, e.g. Trash or SFTP | PCManFM-Qt: local-only actions hidden. Thunar: either native filtering or runtime refusal; no probe record. |
| A07 | Normal local file after A05/A06 | Working probe still appends a record, proving the logging path is functional. |

For A06, use a test-only item in Trash or an already available remote
test location. Do not delete or restore unrelated trash entries, set up
remote credentials, or classify an untested virtual location as passing.
A Thunar stderr diagnostic may not be presented graphically.

## 5. Runtime helper checks

### Duplicate (Thunar)

PCManFM-Qt intentionally does not generate the unrestricted bundled
Duplicate action; verify its absence. The direct CLI remains usable
with either manager. Optional file-only custom versions are described
in [Runtime helpers](runtime-helpers.md).

| ID | Test | Expected |
| --- | --- | --- |
| D01 | Select `copies/sample file.tar.gz`, launch Duplicate | New `sample file.YYYY-MM-DD.HH:MM:SS.tar.gz`; identical content and original unchanged. Repeat; both copies retained, with a numeric suffix if the timestamp collides. |
| D02 | Select `copies/project.v1`, launch Duplicate | Timestamped directory containing nested file and the same literal relative symlink. |
| D03 | Select `copies/dangling`, launch Duplicate | Separate link with unchanged link text `missing`, if the manager exposes the dangling link. |
| D04 | Click Duplicate on the background inside `copies/` if visible | No sibling copy of the displayed directory and no filesystem changes. |
| D05 | Select two items | Duplicate hidden. |
| D06 | CLI numbered naming | Two successive invocations below create `sample file-copy1.tar.gz` and `sample file-copy2.tar.gz`. |

```sh
fm-action-kit run-helper duplicate --naming numbered -- "$FIXTURES/copies/sample file.tar.gz"
fm-action-kit run-helper duplicate --naming numbered -- "$FIXTURES/copies/sample file.tar.gz"
cmp "$FIXTURES/copies/sample file.tar.gz" "$FIXTURES/copies/sample file-copy1.tar.gz"
```

Use fresh fixtures for exact numbered-name expectations. Never run
Duplicate on production data as part of these checks.

### Follow Symbolic Links (both)

Record which file manager actually handles the FileManager1 D-Bus request.
It can be different from the originating manager.

| ID | Selection | Expected |
| --- | --- | --- |
| L01 | `file-link` | Reveal `selection/a.txt`, not the selected link. |
| L02 | `file-link`, `alias-link`, `other-link` | Reveal `a.txt` and `b.txt` without repeated target requests. |
| L03 | `dir-link` | Reveal the actual directory `selection/dir-a`. |
| L04 | File link plus `not-link.txt`; then normal file alone | PCManFM-Qt hides action; Thunar may show it but refuses to reveal. No partial reveal. |
| L05 | Dangling or cyclic link; then valid plus dangling link | No reveal request, even of the valid link in the mixed selection. Menu visibility may depend on whether the file manager exposes the invalid link. |
| L06 | Ordinary directory background | PCManFM-Qt hides it; Thunar may show it but refuses. |
| L07 | Background reached by entering `dir-link` | Reveals target if the manager preserves the link path; otherwise normal-background behavior. Record which path is supplied, rather than marking canonicalization as a defect. |

### Join Images (both)

In `images/`, select `image10.png` then `image2.png` (reverse natural
order). Verify the thumbnail/preview or use ImageMagick identify.

| ID | Test | Expected |
| --- | --- | --- |
| I01 | Single PNG, PNG plus text, directory background | Neither joining action visible. |
| I02 | Select exactly the two original PNGs; Join Images Vertically | A timestamped PNG, 300×500. Red block above blue; transparent padding on the right of the blue block. |
| I03 | Select exactly the two original PNGs again; Join Images Horizontally | A timestamped PNG, 500×300. Red block left of blue; transparent padding below red. |
| I04 | Repeat either join | New output; original images and previous outputs unchanged. |

```sh
magick identify -format '%f %wx%h\n' "$FIXTURES"/images/joined-*.png
```

## 6. Management workflow (CLI, isolated XDG paths)

This procedure does not connect to a real file manager. Run in a subshell
to keep the temporary XDG values out of your normal session. It tests
the same installation layer used by the desktop, without touching your
normal profile. Start with one backend per run:

```sh
(
    set -e
    reject() {
        if "$@"; then
            printf 'Unexpected success: %s\n' "$*" >&2
            exit 1
        fi
    }
    backend=pcmanfm-qt    # repeat with thunar
    sandbox=$(mktemp -d "$FIXTURES/management-XXXXXX")
    export XDG_DATA_HOME="$sandbox/data"
    export XDG_CONFIG_HOME="$sandbox/config"
    export XDG_STATE_HOME="$sandbox/state"
    mkdir -p "$XDG_DATA_HOME" "$XDG_CONFIG_HOME/Thunar" "$sandbox/relocated/actions"
    ln -s "$sandbox/relocated" "$XDG_DATA_HOME/file-manager"
    printf '%s\n' '[Desktop Entry]' 'Type=Action' 'Name=Unmanaged fixture' \
        > "$sandbox/relocated/actions/user-fixture.desktop"
    printf '%s\n' '<actions><action><name>Unmanaged fixture</name><unique-id>user-fixture</unique-id></action></actions>' \
        > "$XDG_CONFIG_HOME/Thunar/uca.xml"

    before=$(sha256sum "$XDG_CONFIG_HOME/Thunar/uca.xml")
    fm-action-kit install --backend "$backend" --action meld --action open-in-emacs \
        --allow-missing-dependencies --dry-run
    test "$before" = "$(sha256sum "$XDG_CONFIG_HOME/Thunar/uca.xml")"
    test ! -e "$XDG_STATE_HOME"
    test ! -e "$sandbox/relocated/actions/fm-action-kit-meld.desktop"
    fm-action-kit install --backend "$backend" --action meld --action open-in-emacs \
        --allow-missing-dependencies
    fm-action-kit status --backend "$backend"
    fm-action-kit update --backend "$backend" --allow-missing-dependencies --dry-run
    fm-action-kit update --backend "$backend" --allow-missing-dependencies

    # Make only the disposable managed entry read-only, then restore its mode.
    if [ "$backend" = pcmanfm-qt ]; then
        config="$sandbox/relocated/actions/fm-action-kit-meld.desktop"
    else
        config="$XDG_CONFIG_HOME/Thunar/uca.xml"
    fi
    mode=$(stat -c '%a' "$config")
    chmod a-w "$config"
    before=$(sha256sum "$config")
    reject fm-action-kit uninstall --backend "$backend" --action meld --dry-run
    chmod "$mode" "$config"
    test "$before" = "$(sha256sum "$config")"

    # Make a semantic local edit to the managed action.
    if [ "$backend" = pcmanfm-qt ]; then
        printf '# local modification\n' >> "$config"
    else
        python - "$config" <<'PY'
import sys
from pathlib import Path
path = Path(sys.argv[1])
text = path.read_text()
old = "<unique-id>fm-action-kit-meld--1</unique-id>"
assert old in text
path.write_text(text.replace(old, "<local-edit/>" + old, 1))
PY
    fi

    fm-action-kit status --backend "$backend"
    before=$(sha256sum "$config")
    reject fm-action-kit update --backend "$backend" --action meld --allow-missing-dependencies
    reject fm-action-kit uninstall --backend "$backend" --action meld
    fm-action-kit update --backend "$backend" --action meld --force \
        --allow-missing-dependencies --dry-run
    test "$before" = "$(sha256sum "$config")"
    fm-action-kit update --backend "$backend" --action meld --force \
        --allow-missing-dependencies
    fm-action-kit status --backend "$backend"
    fm-action-kit unmanage --backend "$backend" --action meld
    fm-action-kit uninstall --backend "$backend" --all
    fm-action-kit status --backend "$backend"
    if [ "$backend" = pcmanfm-qt ]; then
        test -f "$sandbox/relocated/actions/user-fixture.desktop"
        test -f "$config"
        test ! -e "$sandbox/relocated/actions/fm-action-kit-open-in-emacs.desktop"
    else
        grep -q '<unique-id>user-fixture</unique-id>' "$config"
        grep -q '<unique-id>fm-action-kit-meld--1</unique-id>' "$config"
        if grep -q '<unique-id>fm-action-kit-open-in-emacs</unique-id>' "$config"; then
            printf 'Managed Emacs entry was not removed\n' >&2
            exit 1
        fi
    fi

    printf 'Inspect remaining unmanaged files and backups in %s\n' "$sandbox"
)
```

The read-only uninstall preview and two ordinary operations on the
locally modified action are **expected to return nonzero**. Inspect
their diagnostics; the remaining steps should succeed. The subshell
stops on unexpected command failures or failed file assertions.

| ID | Expected |
| --- | --- |
| G01 | Dry run does not create a state manifest or managed files; installation tracks only requested actions. |
| G02 | PCManFM-Qt writes into the canonical relocated directory; Thunar retains the pre-existing native entry. |
| G03 | Update on unchanged entries succeeds without modifying unrelated actions. |
| G04 | Read-only configuration is refused before mutation, even in the preview. |
| G05 | Status reports modified Meld, and ordinary update/uninstall refuse it without changing either managed action. |
| G06 | Forced update preview does not change bytes; actual forced update restores managed Meld and status reports installed. |
| G07 | Unmanage removes ownership, retains Meld, and uninstall --all removes just the still-managed Emacs action. |
| G08 | The original unmanaged fixture and retained Meld are present; the ownership manifest is empty and backups remain. |

An unexpected result should stop that backend's test; inspect before
performing further mutations. The existing automated test suite covers
additional recovery and collision cases.

## 7. Cleanup and release gate

In the disposable desktop session, close its file manager before removing
the probes:

```sh
fm-action-kit uninstall --backend "$backend" \
    --action desktop-test-argv --action desktop-test-missing --dry-run
fm-action-kit uninstall --backend "$backend" \
    --action desktop-test-argv --action desktop-test-missing
```

Remove bundled actions only if you intended to remove them from that
session. This test does not require uninstalling any action from your
regular account. Inspect pending transactions and locally modified
actions rather than forcing their removal. Keep the fixture log and
management sandbox until recording results, then delete only the
specific temporary directory you created, using the file manager or
your ordinary cleanup procedure.

Record results in the [template](desktop-test-results.md). Mark each
check PASS, FAIL, BLOCKED (prerequisite unavailable), or N/A (documented
non-applicability); note the reason and relevant version/diagnostic.
The phase is complete only after actual desktop results have been
reviewed and failures resolved or explicitly accepted. Missing programs
are not passing tests. The procedure itself does not certify either
manager.
