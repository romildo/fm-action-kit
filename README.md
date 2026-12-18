# File Manager Action Kit

A declarative toolkit for portable custom actions across Linux file managers.

**Status:** Phase 1 foundation (`0.1.0.dev0`). This development snapshot validates
and lists definitions; it does not generate, install or execute actions yet.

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

The CLI returns 0 for success, 1 for catalog errors, and 2 for incorrect CLI
usage. Validation never launches the commands described in a catalog.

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
- Native backends planned for PCManFM-Qt and Thunar first; Dolphin and Nemo later.
- Runtime helpers will be implemented separately, with conservative filesystem behavior.

See [action format](docs/action-format.md), [architecture and roadmap](docs/architecture.md)
and [catalog provenance](docs/provenance.md).

## Development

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
