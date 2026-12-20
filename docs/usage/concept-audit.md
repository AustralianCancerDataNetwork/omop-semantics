# Concept audit

The `omop-semantics audit-concepts` command checks the concept IDs distributed with the package against a local OMOP vocabulary, identifying missing, deprecated, replaced and non-standard concepts.

Vocabulary coverage and concept validity depend on the release date and vocabulary selection of each Athena download. As built vocabularies cannot be redistributed, the audit is performed against the local installation.

The audit is read-only. It returns exit code 0 whenever the vocabulary tables can be read, irrespective of its findings, because applications may depend on only a subset of the bundled value sets. It returns exit code 2 only when the vocabulary cannot be reached.

## Installation

The audit uses `oa-configurator` for database connectivity, available as an optional dependency.

```bash
pip install 'omop-semantics[audit]'
```

Install the appropriate database driver if required:

```bash
pip install 'oa-configurator[postgres]'
# or
pip install 'oa-configurator[duckdb]'
```

## Database configuration

By default, the audit uses the stack configuration's `cdm_db` database entry, into which omop-alchemy loads the vocabulary. To use a different default, set `cdm_db` under `[tools.omop_semantics]`. This supports vocabularies stored alongside the CDM or in a separate database or schema.

```bash
omop-semantics audit-concepts
```

To select a different database entry:

```bash
omop-semantics audit-concepts --database other
```

Without a stack configuration, set `ENGINE_CDM` or `ENGINE` to a SQLAlchemy connection URL. The vocabulary tables must be accessible in the default schema.

## Audit results

The report assigns a status to each runtime value set (`runtime.<name>`) and registry instance file, based on the most severe finding among its constituent concepts.

| Status | Interpretation |
|---|---|
| `OK` | All concepts are present, valid and standard. |
| `CHECK` | Contains classification concepts (`standard_concept = 'C'`), typically used as anchors for descendant expansion. |
| `DRIFT` | Contains valid but non-standard concepts, or deprecated or replaced concepts (`invalid_reason` is set). |
| `MISSING` | Contains concepts absent from the local `concept` table, potentially due to incomplete vocabulary coverage. |

Affected units are listed under their respective value sets. The detailed report lists each affected concept once, with the following information:

| Field | Contents |
|---|---|
| `local` | Concept record in the local vocabulary. |
| `fix?` | Valid targets of `Maps to` or `Concept replaced by` relationships. |
| `at` | Instance file locations declaring the concept, including identification of descendant-expanding anchors. |
| `used by` | Runtime value set paths (`runtime.<value set>.<unit>`) containing the concept. |

Review `DRIFT` and `MISSING` findings for value sets used by the application. Missing vocabulary coverage can be addressed locally. Where bundled concept references require updating, raise an issue with the relevant audit findings and suggested replacement concepts.

## Programmatic use

Concept collection, classification and report rendering are available without the optional database dependencies. The audit accepts any lookup implementation conforming to the `ConceptLookup` protocol, which defines `concepts()`, `replacements()` and `vocabulary_version()`.

```python
from omop_semantics.audit import (
    build_report,
    collect_concept_refs,
    render_text,
    runtime_concept_ids,
)
from omop_semantics.runtime.default_valuesets import runtime

report = build_report(
    collect_concept_refs(),
    my_lookup,
    value_sets=runtime_concept_ids(runtime),
    source="my vocabulary",
)

print(render_text(report))
```
