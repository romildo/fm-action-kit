# File Manager Action Kit

A declarative toolkit for portable custom actions across Linux file managers.

**Status:** Phase 2.3 Thunar adapter (`0.1.0.dev4`). This development snapshot
validates and lists definitions and generates PCManFM-Qt DES-EMA files or
a shared Thunar UCA XML document. Runtime helpers and installation remain
planned.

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

The bundled catalog generates ten native actions and reports two skipped
planned helpers (Duplicate and Follow Symbolic Links). Use a fresh output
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

The same ten direct actions generate eleven entries in one `uca.xml`.
Thunar checks local path availability and type/count predicates in its menus.
Additional launch-time guards enforce the file URI scheme and executable
dependencies; the generator reports these as runtime-validation warnings.
Meld has separate file and directory entries, so mixed selections are
excluded. The two planned helpers are still skipped.

See [Thunar generation](docs/thunar.md) for limitations and safe manual
testing. Generation **does not merge an existing Thunar configuration**;
do not replace an existing `uca.xml` with the generated file.

The CLI returns 0 for success (including a whole-catalog export with
reported skips), 1 for validation or generation errors, and 2 for incorrect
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
- Runtime helpers will be implemented separately, with conservative filesystem behavior.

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
dependencies, Ruff, Git, and an `fm-action-kit` command that runs the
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
executables. The two helper declarations are planned identifiers only.

## License

MIT for the new project code. No third-party auxiliary script source is
included in this snapshot. See [provenance](docs/provenance.md).
