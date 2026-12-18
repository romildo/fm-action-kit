# Action definition format, schema version 1

Each YAML file (extension `.yaml` or `.yml`) describes one action. The catalog
loader recursively discovers files, skips symbolic links and rejects duplicate
IDs. Unknown fields, duplicate YAML keys, unsafe YAML tags, ambiguous
cross-field combinations and unsupported schema versions are errors. Catalog
files are trusted configuration, not a sandbox for untrusted YAML.

```yaml
schema_version: 1
id: open-in-emacs
name:
  en: Open in Emacs
  pt_BR: Abrir no Emacs
description:
  en: Open files and directories in Emacs
  pt_BR: Abrir arquivos e diretórios no Emacs
icon: emacs
requires:
  executables: [emacs]
match:
  - count: {min: 1}
    kind: any
    schemes: [file]
    contexts: [selection, background]
run:
  argv:
    - emacs
    - "--"
    - {ref: target.paths}
```

## Fields

| Field | Required | Semantics |
| --- | --- | --- |
| schema_version | Yes | Integer 1 |
| id | Yes | Stable lowercase kebab-case ID, starting with a letter |
| name | Yes | Map of locale to menu label; `en` is required |
| description | No | Localized description, with required `en` if supplied |
| icon | No | Icon theme name |
| requires.executables | No | External executable names or absolute paths; direct command executable is inferred if omitted |
| match | Yes | Nonempty list of alternative clauses |
| run | Yes | Exactly one direct argv or helper invocation |
| backends | No | Optional include/exclude sets of backend IDs |

Translations use language identifiers such as `en`, `fr` and `pt_BR`.
Lookup falls back from exact language/region to language to English.
Action text and arguments must contain valid Unicode scalar values and
exclude ASCII control characters and U+FFFE/U+FFFF, which cannot be
serialized in XML. Selected filesystem paths themselves are supplied
separately at invocation.

## Matching

Clauses are logically ORed. Within a clause all conditions must hold (AND).
An action with two clauses for files and directories matches homogeneous
selections of either kind, not mixed selections.

- `count`: a positive integer or a mapping with inclusive `min` and/or `max`.
  Omitted `min` is 1. Omitted `max` is unbounded.
- `kind`: `files` (non-directory files, not necessarily regular files),
  `directories`, `symlinks` (symbolic link objects, independent of target type),
  or `any`. Backend classification of link-to-directory selections may differ;
  the backend must report inability to express a required distinction.
- `schemes`: nonempty list of allowed URI schemes, default `[file]`.
  All effective items must use an allowed scheme.
- `mime_types`: optional positive list of exact MIME types or `type/*`.
  Each item must match at least one entry. Negation and implementation-specific
  pseudo-MIME types are intentionally not part of v1.
- `patterns`: optional list of basename glob patterns; each effective item must
  match at least one pattern. Backend-equivalent case sensitivity and glob
  implementation must be verified before generating.
- `contexts`: `[selection]` (default), `[background]`, or both. The background
  counts as one effective directory for matching but never as an actual selection.
  It can also match `symlinks` when the displayed directory is supplied as
  a link-object path (not when the manager canonicalizes the path).

## Arguments

A `run.argv` is a nonempty array beginning with a literal executable name or
absolute path. Subsequent values are strings or reference objects; no implicit
shell interpretation or environment expansion occurs. Empty literal arguments
are allowed. A helper uses `run.helper` and an optional `run.args` array,
rather than `argv`. Helper names are validated syntactically in Phase 1;
implementations are allowlisted in Phase 3. Duplicate, Follow Symbolic Links and Append Images are available; other
helper names remain unsupported until registered. See [runtime helpers](runtime-helpers.md).

| Ref | Meaning |
| --- | --- |
| selection.path | First selected local filesystem path |
| selection.paths | All selected local paths, one argument per item |
| selection.uri | First selected URI |
| selection.uris | All selected URIs, one argument per item |
| context.directory | Local directory currently displayed |
| target.directory | Selected directory or background directory; requires exactly one directory in every clause |
| target.paths | All selected local paths, one argument per item; in background context, the current directory as one argument |

All selection references require selection-only clauses. The `target.paths`
reference instead addresses the effective items in either context, and is
always plural even if only one item is present. It does not change the
action's matching rules or menu exposure. Local path references (including
`target.paths`) require `[file]` schemes in every clause. The current directory must be
provided accurately by a backend; it is not interchangeable with a selected
object's parent. A singular reference can declare a literal prefix:

```yaml
run:
  argv:
    - qterminal
    - {ref: target.directory, prefix: "--workdir="}
```

The prefix and resolved path form exactly one argument. Plural references
cannot have prefixes. The backend must offer equivalent argument expansion
or report that it cannot generate the action safely; it must not naïvely
substitute or shell-quote the YAML string. Backend-specific literal escaping,
including percent field-code syntax, is the responsibility of the generator.

## Backend filters

```yaml
backends:
  include: [pcmanfm-qt, thunar]
  exclude: [nemo]
```

Omitted inclusion means all backends. Exclusion removes a backend from the
set. The same ID may not be present in both lists. Filters do not assert that
a backend is compatible. Backend-specific command and condition overrides
are deliberately deferred until concrete generator requirements are known.

## Versioning

The JSON Schema in `schemas/action.schema.json` validates shape; Python
checks semantic invariants such as range ordering and reference compatibility.
The schema version is independent of package release version. Because v1 is
a development format, expect refinements before the first stable release.
