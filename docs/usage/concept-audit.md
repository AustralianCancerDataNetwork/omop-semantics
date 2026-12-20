# Concept audit

The concept audit checks the concept IDs distributed with omop-semantics against a local OMOP vocabulary, identifying missing, deprecated, replaced and non-standard concepts.

Vocabulary coverage and concept validity depend on the release date and vocabulary selection of each Athena download. As built vocabularies cannot be redistributed, the audit is performed against the local installation.

The audit is read-only. It exits 0 whenever it can read the vocabulary, even when it reports findings, since most applications use only some of the bundled value sets. It exits 2 when the vocabulary cannot be reached.

## Running it

The audit is a repository script, `scripts/audit_concepts.py`, not part of the installed package. It reads the vocabulary through [omop-alchemy](https://github.com/AustralianCancerDataNetwork/omop-alchemy), which itself depends on omop-semantics, so the script's dependencies live in the repository's `audit` dependency group.

From an omop-semantics checkout:

```bash
uv run --group audit scripts/audit_concepts.py
```

The `audit` group installs omop-alchemy with the PostgreSQL and DuckDB drivers. It audits the omop-semantics in the checkout.

## Database configuration

The audit uses omop-alchemy's stack-config database, `cdm_db` under `[tools.omop_alchemy]`, which is where omop-alchemy loads the vocabulary. Vocabularies stored alongside the CDM or in a separate database or schema are both supported. Set it up with `omop-config configure omop_alchemy` if you have not already.

To select a different database entry:

```bash
uv run --group audit scripts/audit_concepts.py --database other
```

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
