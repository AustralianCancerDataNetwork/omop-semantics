# Fallback Concepts

`omop_semantics.unknowns` loads a small catalogue of behavioural fallbacks. The identifiers and reasons live in `schema/instances/unknowns.yaml` and are validated against `schema/configuration/core/omop_unknowns.yaml`.

These entries are not part of the value-set runtime: `reason` records why a fallback was chosen, not membership in an OMOP value set.

```python
from omop_semantics.unknowns import UNKNOWN

UNKNOWN["generic"].concept_id  # → 4129922
UNKNOWN["cob"].reason          # → "missing"
```

## Catalogue

| Key | Reason |
|---|---|
| `generic` | `missing` |
| `cob` | `missing` |
| `therapeutic_regimen` | `mapping_failed` |

`UNKNOWN` is read-only. Each entry is an `UnknownValue` with `concept_id`, `label` (its key) and `reason`.

## Reasons

| Reason | Meaning |
|---|---|
| `missing` | The source value was absent. |
| `mapping_failed` | A source value was present but could not be mapped. |

The reasons are available as the `UnknownReason` enum from `omop_semantics.unknowns`.
