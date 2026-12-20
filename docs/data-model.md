# Data Model

## Semantic primitives

A **semantic primitive** describes what kind of OMOP thing something is, without saying anything about which CDM table it goes in.

There are four:

**`OmopConcept`**  
A single OMOP concept_id. Use this when exactly one concept is valid for a slot.

**`OmopGroup`**  
A named set of OMOP concepts defined by their relationship to one or more anchor (`parent_concepts`) concepts. The group's meaning is: "any standard descendant of these anchors." The library itself does not expand descendants — that belongs in a downstream database-aware layer. What the library stores and resolves are the anchor ids.

**`OmopEnum`**  
An explicitly listed, static set of concepts. Use this for short, stable lists that should not change dynamically with vocabulary updates (e.g. the T/N/M staging axes, episode type codes).

**`OmopValueSet`**  
A composite of the above. Use this when a template slot accepts concepts from multiple groups or enums — for example, a staging template whose entity could be T-stage, N-stage, or group-stage concepts.

At runtime, all four resolve to `set[int]` via `OmopSemanticResolver.resolve()`.

## Semantic units

A **semantic unit** is a named concept set published by the value-set runtime, such as `runtime.staging.t_stage_concepts`. It combines at most one `OmopGroup` with any number of exact `OmopEnum` or `OmopConcept` members, and exposes them as `.parent_ids`, `.excluded_parent_ids` and `.exact_ids`. The [concept-set contract](valuesets.md#concept-set-contract) defines which concepts a unit denotes. Expanding descendants is left to the consumer's vocabulary.

## Templates

A **template** binds a semantic primitive to a CDM row shape. It has:

- a **role** (e.g. `"demographic"`, `"staging"`, `"modifier"`)
- an **entity_concept** — the semantic primitive defining valid values for the CDM concept slot
- an optional **value_concept** — the semantic primitive defining valid values for the value slot
- a **cdm_profile** — the CDM row shape (see below)

Templates are the primary unit of semantic convention. A template says: "the 'Country of birth' demographic observation lives in the `observation` table, uses `observation_concept_id` for the concept, and the valid concept is `{4155450}`."

## CDM profiles

A **profile** describes the shape of a CDM row without making any semantic claim. It names:

- the target CDM table
- the concept slot (e.g. `observation_concept_id`)
- optionally, the value slot (e.g. `value_as_concept_id`, `value_as_string`, `value_as_number`)
- optionally, richer structural slots such as:
  - `unit_slot`
  - `operator_slot`
  - `modifier_slot`
  - `extra_concept_slots`
  - `numeric_slots`
  - `string_slots`
  - `reference_slots`

Shipped profiles include `observation_simple`, `observation_coded`, `observation_string`, `observation_numeric`, `observation_numeric_with_unit`, `observation_with_qualifier`, `measurement_numeric`, `measurement_numeric_with_unit`, `measurement_numeric_with_operator`, `measurement_coded`, `measurement_simple`, `procedure_simple`, `procedure_with_inline_modifier`, `condition_simple`, `condition_with_status`, `drug_exposure_simple`, `drug_exposure_dose`, `drug_exposure_with_quantity_and_days_supply`, `drug_exposure_with_route`, `device_simple`, `visit_simple`, `death_simple`, `specimen_simple`, and `specimen_with_site_status_quantity`.

A profile is structural. A template gives it semantic meaning.

## Projection

Turning a grounded semantic result into CDM rows and links is the job of [semantic projection](projection.md) (`omop_semantics.projection`), which builds on these profiles. 

## Profile groups

A **profile group** is a named family of admissible profiles. For example, `ObservationProfiles` groups `observation_simple`, `observation_coded`, and `observation_string`. Profile groups are used for documentation and routing logic — they describe which shapes are valid within a broad CDM family.

## Registry organisation

**`RegistryGroup`** is an organisational container for templates within a registry file. It has a name, a role, and a list of templates. Registry groups exist for readability and navigation; they carry no semantic meaning.

**`RegistryFragment`** is the top-level structure of a registry YAML file. It contains a list of `RegistryGroup` instances. Multiple fragments can be merged at load time.

## Anchor ids versus descendant expansion

The runtime resolves `OmopGroup` to its `parent_concepts` anchor ids — not to a database-expanded descendant set. This is intentional: the library is portable and requires no live vocabulary connection.

If your downstream logic needs the full descendant set, use the anchor ids from `entity_concept_ids` as the input to a vocabulary query in your database layer.
