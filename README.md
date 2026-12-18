# File Manager Action Kit

A declarative toolkit for portable custom actions across Linux file managers.

**Status:** Phase 5.1 Release Readiness Review (`0.1.0.dev9`). This development
snapshot validates and lists definitions, generates PCManFM-Qt DES-EMA files
or a shared Thunar UCA XML document, and implements Duplicate, Follow
Symbolic Links and Append Images runtime helpers. Per-user installation,
updates, uninstall, relinquishing ownership, status and interrupted-operation
recovery are available. See the [release readiness review](docs/release-readiness.md)
for the automated review results and remaining release gates. Phase 5.2
desktop acceptance is in progress; see the [desktop test protocol](docs/desktop-testing.md).

## Getting started

Requires Python 3.11 or later. From a checkout:

```sh
python -m venv .venv
. .venv/bin/activate
python -m pip install '.[dev]'
fm-action-kit --version
fm-action-kit validate
fm-action-kit list
fm-action-kit list --locale pt_BR
```

To validate your own catalog rather than the bundled one:

```sh
fm-action-kit validate --catalog ./my-actions
```

### Generate PCManFM-Qt actions

```sh
fm-action-kit generate --backend pcmanfm-qt --output ./generated/pcmanfm-qt
```

The bundled catalog generates thirteen actions and skips only Duplicate
(which lacks an observable selection-only context on this backend).
Follow Symbolic Links checks link kind in the menu and again at execution. Use a fresh output
directory; generation does not overwrite files, install actions, or run any
of the catalog commands.

To export specific actions:

```sh
fm-action-kit generate --backend pcmanfm-qt --output ./generated/diff \
  --action meld --action vscode-diff
```

Emacs and Emacs Client can open any nonempty selection of local paths or
the current directory from the folder background. Emacs starts a new
process; Emacs Client creates a new graphical frame in a server and starts
a daemon if needed.

An explicit action list or `--strict` requires every requested action to be
compatible before creating files. See [PCManFM-Qt generation](docs/pcmanfm-qt.md)
for compatibility details and manual desktop testing.

### Generate Thunar custom actions

```sh
fm-action-kit generate --backend thunar --output ./generated/thunar
```

Ten direct actions plus Duplicate, Follow Symbolic Links and both image
joining actions generate fifteen entries in one `uca.xml`.
Thunar checks local path availability and type/count predicates in its menus.
Additional launch-time guards enforce the file URI scheme and executable
dependencies; the generator reports these as runtime-validation warnings.
Meld has separate file and directory entries, so mixed selections are
excluded. Duplicate has an additional runtime guard for selection-only
invocation; Follow Symbolic Links validates every effective link object
at invocation. It also supports directory-link backgrounds.

See [Thunar generation](docs/thunar.md) for limitations and safe manual
testing. Generation **does not merge an existing Thunar configuration**;
do not replace an existing `uca.xml` with the generated file.

### Install and manage actions

Preview changes before applying them:

```sh
fm-action-kit install --backend pcmanfm-qt --dry-run
fm-action-kit install --backend pcmanfm-qt --action meld --action open-in-emacs
fm-action-kit status --backend pcmanfm-qt
fm-action-kit update --backend pcmanfm-qt --dry-run
fm-action-kit uninstall --backend pcmanfm-qt --action meld --dry-run

# If a managed action was locally edited, choose how to resolve it:
fm-action-kit update --backend thunar --action meld --force --dry-run
fm-action-kit uninstall --backend thunar --action meld --force --dry-run
fm-action-kit unmanage --backend thunar --action meld --dry-run
```

Both backends support selective installs, dependency checks, safe backups
and removal of only tracked actions. Thunar merges individual entries
without adopting or deleting existing unmanaged entries. Close the file
manager before changing its configuration. See [installation and management](docs/installation.md)
for dependency overrides, XDG locations, NixOS/Home Manager considerations,
ownership and recovery.

### Run the Duplicate helper directly

```sh
fm-action-kit run-helper duplicate -- /path/to/report.tar.gz
# Example: /path/to/report.2026-12-18.11:30:45.tar.gz
fm-action-kit run-helper duplicate --naming numbered -- /path/to/report.tar.gz
# Creates /path/to/report-copy1.tar.gz (or the next free number).
```

The helper copies one local regular file, directory or symbolic link.
It preserves link text, including dangling links, and never replaces an
existing destination. Timestamp-based naming uses local time by default;
numbered naming remains optional. Both preserve common compound archive
extensions. A private sibling staging directory and Linux's
atomic non-replacing rename prevent partial publication and collision
overwrites. Unsupported objects and filesystems are refused. See
[Runtime helpers](docs/runtime-helpers.md) for metadata policy, limitations,
safe tests, and how to generate a file-only Duplicate action for PCManFM-Qt.

### Reveal the targets of symbolic links

```sh
fm-action-kit run-helper follow-symlink -- ./link-one ./link-two
```

The helper resolves every selected link to its existing final target,
deduplicates the resulting file URIs, and requests their selection in their
parent folders via the session bus's FileManager1 service. Any invalid link
rejects the whole request. It requires GLib's `gdbus` on PATH and a working
desktop D-Bus service. Both backends support the bundled definition,
including a folder background reached through a symbolic link if the
file manager supplies that link path. Thunar cannot hide non-link
selections at menu time but refuses them at execution.
See [Runtime helpers](docs/runtime-helpers.md).

### Join images

```sh
fm-action-kit run-helper append-images --direction vertical \
    --output joined.png -- image1.png image2.png image3.png
```

The two context-menu actions use the same ImageMagick 7 (`magick`) helper
with natural filename order, transparent padding and automatically named
timestamped PNG output in the shared input directory. The direct CLI
preserves supplied order by default and supports explicit PNG, JPEG and
WebP output paths, alignment and padding color. Existing files are never
replaced. See [Runtime helpers](docs/runtime-helpers.md) for supported
static raster formats, limits and manual tests.

The CLI returns 0 for success (including a whole-catalog export with
reported skips), 1 for validation, generation or management errors, and 2 for incorrect
CLI usage.

If you already have PyYAML and jsonschema, you can work from the source tree
without building the distribution:

```sh
PYTHONPATH=src python -m fm_action_kit validate
PYTHONPATH=src python -m fm_action_kit list --locale pt_BR
```

## Design

- One versioned YAML definition per action, with English and optional translations.
- Normalized, immutable Python model.
- Portable structured command arguments, not shell command strings.
- Strict structural and cross-field validation, including catalog-wide uniqueness.
- PCManFM-Qt and Thunar backends; Dolphin and Nemo remain planned.
- Allowlisted runtime helpers with conservative filesystem behavior.

See [action format](docs/action-format.md), [architecture and roadmap](docs/architecture.md),
[backend contract](docs/backends.md) and [catalog provenance](docs/provenance.md).

## Development

### NixOS development

From the repository root, start a development shell using your configured
Nixpkgs:

```sh
nix-shell
```

The shell provides Python with the project's runtime and development
dependencies, Ruff, Git, GLib’s `gdbus`, ImageMagick 7, and an `fm-action-kit` command that runs the
working tree directly. No virtual environment or pip installation is needed.

```sh
fm-action-kit validate
fm-action-kit list --locale pt_BR
python -m pytest
ruff check .
python -m build --no-isolation
```

Use `--no-isolation` to build with the Hatchling dependency already
provided by Nix rather than fetching Python build dependencies from PyPI.
The development shell uses your configured `<nixpkgs>`; it is not pinned.

### Other Linux distributions

```sh
python -m pytest
ruff check .
python -m build
```

The same tests also run without pytest:

```sh
PYTHONPATH=src python -m unittest discover -s tests -v
```

The wheel includes the shipped action catalog and schema; source checkouts use
the canonical top-level directories. Catalog definitions are not runtime
executables. Duplicate, Follow Symbolic Links and Append Images are registered helpers.

## License

MIT for the new project code. No third-party auxiliary script source is
included in this snapshot. See [provenance](docs/provenance.md).
