# Value Sets

The value-set runtime gives you stable named concept ids with attribute-style access. It is the right choice for application logic, ETL constants, and validation rules where you want a consistent named import rather than a hardcoded integer.

```python
from omop_semantics.runtime.default_valuesets import runtime

runtime.types.disease_episode_types.episode_of_care  # → 32533
runtime.staging.t_stage_concepts.t3                  # → 1634376
runtime.genomic.genomic_value_group.genomic_positive  # → 9191
```

## Object hierarchy

The runtime is a four-level namespace:

```
RuntimeValueSets (runtime)
  └── RuntimeValueSet (runtime.staging)
        └── RuntimeSemanticUnit (runtime.staging.t_stage_concepts)
              ├── RuntimeEnum    — exact, fixed concept list
              ├── RuntimeGroup   — descendant-expanding anchors
              └── OmopConcept    — exact singleton
```

Access remains scoped to each level of the hierarchy. A value set exposes its
semantic-unit names, and a semantic unit exposes the labels from its constituent
groups, enums, and concepts. For example,
`runtime.staging.t_stage_concepts.t3` returns the concept id, while
`runtime.staging.t3` raises `AttributeError` because `t3` is not a semantic-unit
name.

A semantic unit can compose one group with exact enums or named concepts. This
keeps expansion semantics explicit while publishing one governed concept set:

```python
surgery = runtime.cancer_procedures.cancer_indicating_surgery
surgery.parent_ids           # anchors whose descendants are included
surgery.exact_ids            # concepts matched exactly
surgery.excluded_parent_ids  # anchors whose descendants are excluded
```

### Groups are always groups

Attribute access to a group always returns the `RuntimeGroup`. 

A group with exactly one parent anchor and no exclusions is a singleton (`.is_singleton`). For those, `int(group)` and `group.value` return the anchor's concept ID. That ID is still an anchor: the group denotes it and all its descendants. Both raise `ValueError` for groups with several parents or with excluded anchors.

```python
metastatic = runtime.condition_modifiers.metastatic_disease_concepts
group = metastatic.metastatic_disease_concepts   # RuntimeGroup
int(group)                                       # 36769180, the anchor
group.parent_ids                                 # {36769180}
```

### Available methods

All labelled-concept types expose label lookup and a sorted `.labels` list. Their set accessors differ:

| Runtime type | Attribute / Method | Returns |
|---|---|---|
| `RuntimeEnum` | `.ids`, `.mapper()` | complete exact members |
| `RuntimeGroup` | `.parent_ids`, `.parent_mapper()` | descendant-expanding inclusion anchors |
| `RuntimeGroup` | `.excluded_parent_ids`, `.excluded_parent_mapper()` | descendant-expanding exclusion anchors |
| `RuntimeSemanticUnit` | `.exact_ids`, `.exact_mapper()` | enum and named-concept members matched exactly |
| `RuntimeSemanticUnit` | `.parent_ids`, `.parent_mapper()` | descendant-expanding inclusion anchors from its governed group |
| `RuntimeSemanticUnit` | `.excluded_parent_ids`, `.excluded_parent_mapper()` | descendant-expanding exclusion anchors from its governed group |

Groups have no flat `.ids` or `.mapper()`, because inclusion and exclusion anchors expand differently: pick `.parent_ids` or `.excluded_parent_ids`. `RuntimeSemanticUnit` has no `.ids` either; use `.exact_ids`, `.parent_ids` and `.excluded_parent_ids`. Only `RuntimeEnum` has `ids`, because every member of an enum is exact.

Attribute lookup on a `RuntimeSemanticUnit` reaches member **labels** only. To call a member's own methods, go through the unit's `.enums`, `.groups` and `.concepts` dictionaries, for example `unit.groups[...]`.

### Concept-set contract

A semantic unit denotes this concept set:

```
(descendants(parent_ids) − descendants(excluded_parent_ids)) ∪ exact_ids
```

`descendants(a)` is every `descendant_concept_id` in the OMOP `concept_ancestor`
table whose `ancestor_concept_id` is `a`, at any level of separation:

```sql
SELECT descendant_concept_id
FROM concept_ancestor
WHERE ancestor_concept_id IN (:anchors)
```

- **The anchor is included.** `concept_ancestor` holds a level-0 row from every standard and classification concept to itself. Value-set anchors are always standard or classification concepts (shipped concept IDs are standard-only), so every anchor is in its own expansion.
- **Every stored row counts**, including level-0 rows between different concepts, such as a branded drug under its clinical drug.
- **It is `concept_ancestor`, not a walk of `Is a`.** `concept_ancestor` also carries classification hierarchies such as ATC and HemOnc that strict `Is a` does not, and an exclusion may cross between them (for example `runtime.sact.sact_drug_classification`). Tools that also traverse non-standard concepts, such as omop-graph's walk mode, answer a different question and are not this contract.
- **Exclusions subtract only from descendant expansions.** An exact member always stays, even when an excluded anchor covers it. ATLAS instead applies exclusions after the union: `(descendants(parents) ∪ explicit) − descendants(excluded)`.
- **Exact members are not expanded.** Each is a member because it is listed.
- **Mapping is not part of the rule.** Adding concepts that `Maps to` a member, as ATLAS's "include mapped" does, is a consumer option on top of it.


## What value sets are available

The shipped value sets are defined in `instances/valuesets.yaml`. Current top-level names:

| Name | Contents |
|---|---|
| `genomic` | Genomic result values and mapped gene types |
| `modifiers` | Modifier fields and tables |
| `types` | Episode types and source types |
| `treatment_modifiers` | Treatment intent, modality, and modifier values |
| `condition_modifiers` | Condition modifier values, a narrow metastatic-disease descendant group, tumour grade, numeric modifiers, and condition status |
| `nlp` | Document type, encoding, and language |
| `cancer_procedures` | Consult types, provider specialties, governed radiotherapy, cancer-indicating surgery, diagnostic/staging procedures, and location |
| `sact` | SACT drug inclusion and exclusion anchors |
| `measurements_numeric` | Body size units and measurements, radiation dose units, lab values, smoking, PROMs, performance status |
| `staging` | T, N, M, and group stage concepts plus stage edition |
| `visits` | Visit modalities |
| `observations` | Demography and SACT concepts, the family-history observation concept, and yes/no answers |

## Value set conventions

All concept IDs in the shipped value sets and registry instances are standard OMOP concepts.

### Source types

`runtime.types.source_types` contains standard Type Concepts, which record the provenance of a CDM record. Records taken from the electronic health record use `ehr` or a more specific EHR member. Records derived by a defined algorithm use `standard_algorithm`, or `standard_algorithm_from_ehr` where the inputs are EHR records.

### Visit modalities and provider specialties

`runtime.visits.visit_modalities.telehealth` is the standard Visit concept Telehealth.

`runtime.cancer_procedures.encounter_provider_specialty` and the provider specialty registry contain standard Provider concepts. `geneticist` is Clinical Genetics and Genomics (MD), and `medical_doctor` is Physician.

## Loading your own value sets

The default `runtime` object loads the shipped enumerators and value sets at import time. To load a custom set instead, use the compiler directly:

```python
from linkml_runtime.loaders import yaml_loader
from omop_semantics.schema.generated_models.omop_named_sets import CDMSemanticUnits
from omop_semantics.runtime.value_sets import (
    index_semantic_units,
    interpolate_valuesets,
    compile_valuesets,
)
from omop_semantics import INSTANCE_DIR

enumerators = yaml_loader.load(
    str(INSTANCE_DIR / "enumerators.yaml"),
    target_class=CDMSemanticUnits,
)
idx = index_semantic_units(enumerators)
value_sets = yaml_loader.load_as_dict(str(INSTANCE_DIR / "valuesets.yaml"))
value_set_objects = interpolate_valuesets(value_sets, idx)
runtime = compile_valuesets(value_set_objects)
```

Substitute your own YAML file paths to load project-specific value sets or extend the shipped ones. To combine a group with exact members in one unit, use a named composite entry: see [`valuesets.yaml`](schema-and-instances.md#valuesetsyaml).

## API reference

::: omop_semantics.runtime.value_sets.RuntimeValueSets

::: omop_semantics.runtime.value_sets.RuntimeValueSet

::: omop_semantics.runtime.value_sets.RuntimeSemanticUnit

::: omop_semantics.runtime.value_sets.RuntimeEnum

::: omop_semantics.runtime.value_sets.RuntimeGroup

::: omop_semantics.runtime.value_sets.compile_valuesets

::: omop_semantics.runtime.value_sets.interpolate_valuesets

::: omop_semantics.runtime.value_sets.index_semantic_units
