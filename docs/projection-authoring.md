# Authoring shapes

This page describes the fields of a shape and a binding, the order in which a row is built, and how the result status is decided. The [overview](projection.md) explains projection with a cancer diagnosis form, and the [worked examples](projection-examples.md) show complete shapes with their output.

## An annotated shape

This is the shape used for the cancer diagnosis form in the overview. Select a (+) marker to read the note for that line.

```yaml
shapes:
  - name: cancer_diagnosis_with_tumour_size # (1)!
    version: "1"
    roles: [diagnosis, size_test, size] # (2)!
    context: [diagnosis_date, visit_date, visit, status, size_unit]
    optional_context: [diagnosis_date, status] # (3)!
    rows:
      - id: diagnosis
        profile: condition_with_status # (4)!
        concept: {role: diagnosis} # (5)!
        constraints:
          - {kind: domain, reference: Condition} # (6)!
        value: {kind: presence} # (7)!
        context:
          event_date: # (8)!
            - source: {context: diagnosis_date}
            - source: {context: visit_date}
          visit: {context: visit}
        derivations:
          - target_slot: condition_status_concept_id # (9)!
            source: {context: status}
            when: {source: {context: status}, test: answered}
            mapping: {external_map: diagnosis-status}
      - id: tumour_size
        profile: measurement_numeric_with_unit
        concept: {role: size_test}
        required: false # (10)!
        value:
          kind: numeric_with_unit
          source: {role: size}
          unit: {source: {context: size_unit}}
        context:
          event_date:
            - source: {context: diagnosis_date}
            - source: {context: visit_date}
          visit: {context: visit}
    links:
      - source_row: tumour_size # (11)!
        target_row: diagnosis
        mechanism: measurement
```

1.  The name and version appear in every result. A site file can replace the shape by using the same name.
2.  Inputs are declared by name. A binding maps each name to a column in one source.
3.  A binding may leave these inputs out. A source that never records a date of diagnosis can still use the shape.
4.  The CDM profile sets the table and the columns this row may fill. `condition_with_status` adds `condition_status_concept_id`.
5.  The concept ID is read from the record. It can also be fixed to a registry concept, such as `observations.yes_no_answers.yes`.
6.  Without a vocabulary connection this check is reported as `deferred`.
7.  The condition has no value column, so the row records only that the diagnosis exists.
8.  Date sources are tried in order. The visit date is used when the date of diagnosis is blank.
9.  The status column is filled from the site's code list, and only when a status was recorded. An unlisted code leaves the column blank and adds an issue.
10. A blank tumour size adds an issue but leaves the result `ok`.
11. The measurement's `measurement_event_id` will point at the diagnosis row.

The rest of this page covers each field in turn.

## Shape fields

| Field | Meaning |
| --- | --- |
| `name`, `version` | Identify the shape. Both are reported in every result. |
| `roles` | Names for the clinical inputs, such as concepts and values. |
| `context` | Names for supporting inputs, such as dates, visit, care site, units and flags. |
| `optional_roles`, `optional_context` | Inputs a binding may leave out. Each must also be listed in `roles` or `context`. |
| `code_groups` | Named groups of source codes, such as `yes` and `no`, that each binding fills in. |
| `rows` | One or more CDM rows. |
| `links` | Relationships between a projected row and another local or bound row. |
| `notes` | Free text for reviewers. |

Roles and context are handled the same way at runtime. Keeping them separate shows a reader which inputs carry the clinical meaning.

A shape reads an input wherever it names one:

```yaml
source: {role: size}
source: {context: visit_date}
```

## Rows

| Field | Meaning |
| --- | --- |
| `id` | Names the row in results and links. |
| `profile` | A CDM profile from the registry, such as `measurement_numeric_with_unit`. It sets the table and the columns the row may fill. |
| `concept` | An input holding a concept ID, or a registry concept written as `value_set.unit.label`. |
| `value` | How the value columns are filled. See [value kinds](#value-kinds). |
| `required` | Defaults to `true`, and a row that cannot be built then makes the result `partial`. With `false`, the problem is listed as an issue and the result can still be `ok`. |

## Value kinds

The kind must match the profile's value column.

| Kind | Columns written | Example |
| --- | --- | --- |
| `presence` | none | `{kind: presence}` |
| `coded` | `value_as_concept_id`, read as a concept ID or through a map | `{kind: coded, source: {role: answer}, mapping: {code_map: [{code: "Y", concept: observations.yes_no_answers.yes}]}}` |
| `ordinal` | `value_as_concept_id`, with a one-based `value_rank` on the row | as `coded`, plus `order: [condition_modifiers.tumor_grade.grade_1, ...]` |
| `numeric` | `value_as_number`, and `operator_concept_id` if the profile has one | `{kind: numeric, source: {role: value}}` |
| `numeric_from_code` | `value_as_number`, looked up from a code | `{kind: numeric_from_code, source: {role: score}, mapping: {code_map: [{code: mild, number: 1}]}}` |
| `numeric_with_unit` | `value_as_number` and `unit_concept_id`, with an optional operator and reference range | below |
| `partial_date` | `value_as_string`, as `YYYY`, `YYYY-MM` or `YYYY-MM-DD` | `{kind: partial_date, year: {role: year}, month: {role: month}}` |

A `numeric_with_unit` value can restrict and convert units:

```yaml
value:
  kind: numeric_with_unit
  source: {role: value}
  unit:
    source: {context: unit}
    allowed: measurements_numeric.body_size_units
    canonical: measurements_numeric.body_size_units.kg
    conversions:
      - {unit: measurements_numeric.body_size_units.lb, factor: 0.45359237}
  operator: {role: operator}
  range_low: {context: range_low}
  range_high: {context: range_high}
```

A unit outside `allowed` is invalid. Values in another unit are converted as `value × factor + offset` and stored in the `canonical` unit, and so is the reference range. An allowed unit with no conversion to the canonical unit is invalid. [Worked example 2](projection-examples.md#worked-example-2-body-weight-in-kilograms-or-pounds) shows each case.

An ordinal lists its categories in order in the shape, because the order belongs to the scale and is the same for every source.

## Code maps

A map turns a source code into a concept ID or a number.

| Map | Where the source codes are listed | Typical use |
| --- | --- | --- |
| `code_map: [{code: "2", concept: value_set.unit.label}]` | in the shape | codes that are part of the shape's definition |
| `external_map: diagnosis-status` | in a map the caller passes to the runtime | a site's own code list, such as one from an STCM |
| `binding_codes: [{codes_from: yes, concept: ...}]` | in each binding's code groups | a fixed meaning that each source codes differently |
| `registry_labels: value_set.unit` | the registry's labels, such as `primary_diagnosis` | a source already recoded to registry labels |

The caller loads external maps and passes them by name:

```python
ShapeRuntime.from_yaml_paths(
    ["site.yaml"],
    external_maps={"diagnosis-status": {"principal": 32902, "secondary": 32908}},
)
```

Each result lists the external maps it used, with a SHA-256 digest of each map's contents. A source that sends registry labels depends on those labels, so renaming one changes what the source must send.

## Conditions

Several fields take a condition on an input. There are four tests:

```yaml
when: {source: {role: answer}, test: in, codes: ["1", "2"]}
when: {source: {role: answer}, test: not_in, codes_from: [yes, no]}
when: {source: {context: status}, test: answered}
when: {source: {context: status}, test: unanswered}
```

`codes` lists codes in the shape, and `codes_from` uses the binding's code groups. Give one or the other.

## Skipping and failing rows

`suppress_when` skips a row when its condition holds, and the result records a `drop` decision.

`special_values` handle answers that are not real values. The first rule whose condition holds is applied:

```yaml
special_values:
  - source: {role: answer}
    when: {source: {role: answer}, test: unanswered}
    mode: drop
    reason: missing
  - source: {role: answer}
    when: {source: {role: answer}, test: in, codes: ["declined"]}
    mode: keep_as_value
    reason: asked_declined
    unknown: generic
```

| Mode | Effect |
| --- | --- |
| `drop` | Skips the row and records the reason. |
| `fail` | Makes the result `invalid` and records the reason. |
| `keep_as_value` | Keeps the row and writes the named fallback concept from the [unknowns catalogue](unknowns.md) as its coded value. |

The reasons are `missing`, `mapping_failed`, `asked_unknown`, `not_asked` and `asked_declined`. They follow the HL7 null flavours and the [FHIR data absent reasons](https://hl7.org/fhir/valueset-data-absent-reason.html).

## Derivations

A derivation fills one more column of the row from another input:

```yaml
derivations:
  - target_slot: condition_status_concept_id
    source: {context: status}
    when: {source: {context: status}, test: answered}
    mapping: {external_map: diagnosis-status}
    required: false
```

The target must be an extra concept column or a numeric column of the profile. When a derivation fails, its column is left blank, an issue is recorded and the row is kept. With `required: true`, a missing or unmapped input makes the result `partial`, and an unreadable input makes it `invalid`.

## Dates, visits and care sites

```yaml
context:
  event_date:
    - source: {context: form_date}
      when: {source: {context: use_form_date}, test: in, codes: ["yes"]}
    - source: {context: visit_date}
  visit: {context: visit}
  care_site: {context: site}
```

Date sources are tried in order. Each entry takes either `source` for a complete ISO date or `parts` for separate year, month and day inputs. An optional `when` can gate either entry. A source is skipped when its condition does not hold, its ISO date is blank, or its parts cannot supply a complete date. If no source gives a date, the row cannot be built. Malformed inputs and impossible dates make the result `invalid`.

This UDS4 milestone example binds the three roles to `deathyr`, `deathmo` and `deathdy`, and the report date to `visitdate_m1`.

```yaml
context:
  event_date:
    - parts:
        year: {role: deathyr}
        month: {role: deathmo}
        day: {role: deathdy}
        unknown_codes:
          month: ["99"]
          day: ["99"]
        estimate:
          month: december_31
          day: last_day_of_month
  event_date_not_after: {context: milestone_form_date}
```

List unknown codes under the component they belong to. Blank values and declared codes make that component missing. A missing year always advances to the next source. With a known year, `month: december_31` estimates an unknown month as December 31 and records any supplied day it drops. With a known month, `day: last_day_of_month` estimates an unknown day as the last day of that month. A missing part without an applicable estimate advances to the next source.

The optional `event_date_not_after` is an inclusive upper bound on the selected date, and must be supplied as a complete date:

- An estimated date above the bound is pulled back to the bound. For example, a death known only as "2024" is estimated as 2024-12-31, and a bound of 2024-06-30 moves it to 2024-06-30.
- A bound earlier than the known parts allow (before January 1 when the month is unknown, or before the first of the month when only the day is unknown) makes the result `invalid`.
- An exact date above the bound makes the result `invalid`.

Each row built from an estimate has an entry in `ProjectionResult.estimated_dates`: which date source was used, the known and imputed parts, and the estimate before and after the bound was applied.

Visit and care-site inputs are positive integer IDs, and each needs the matching column in the profile.

## Constraints

The `constraints` list checks the row's main concept. These checks are recorded with `origin: shape`.

| Kind | Reference | Passes when the concept is |
| --- | --- | --- |
| `exact` | `value_set.unit.label` | that concept |
| `members` | `value_set.unit` | one of the unit's listed concepts |
| `descendants` | `value_set.unit` | below one of the unit's anchor concepts, and not below its exclusions |
| `composite` | `value_set.unit` | a listed concept, or below an anchor |
| `standard_only` | none | a standard concept |
| `domain` | an OMOP domain, such as `Condition` | in that domain |

Checks that need the vocabulary use a `VocabularyOracle` passed to the runtime
(`omop_semantics.projection.oracle`). It asks six questions, and each method's
docstring states what a correct answer is:

| Method | Correct answer |
| --- | --- |
| `is_descendant(concept_id, ancestor_id)` | a `concept_ancestor` row with that ancestor and descendant exists, including the self row of a standard or classification concept (the [concept-set contract](valuesets.md#concept-set-contract)) |
| `is_standard(concept_id)` | `standard_concept = 'S'` and valid |
| `domain_of(concept_id)` | its `domain_id`; `None` if unknown or invalid |
| `reverse_relationship_concept_id(concept_id)` | the reverse relationship's concept ID; `None` if not a relationship concept |
| `domain_concept_id(domain_id)` | the domain's concept ID; `None` if there is no such domain |
| `closed_answer_concept_ids(question_concept_id)` | targets of valid `Has Answer` rows; `None` if there are none (never an empty set); `CheckStatus.deferred` if the vocabulary could not be read |

omop-alchemy provides one for an OMOP database (`omop_alchemy.toolkit.core.concepts.AlchemyVocabularyOracle`,
with the `semantics` extra). If you write your own, test it with
`check_vocabulary_oracle`, which returns every rule it breaks:

```python
from omop_semantics.projection import check_vocabulary_oracle

assert check_vocabulary_oracle(my_oracle, shapes=shape_runtime) == ()
```

The concepts it asks about come from omop-semantics content: the shipped
registry's anchors and exact members, and the relationship concepts of the
`fact_relationship` links in the shapes you pass. So it runs against any full
OMOP vocabulary; pass `concept_ids=` for a vocabulary that holds only some
concepts. The runtime caches every answer, so an oracle can answer one concept
at a time.

Without an oracle, checks that the registry alone can answer still run. For example, a concept that is itself an anchor passes `descendants`. Other checks are reported as `deferred` and do not count as passed. A failed check makes the result `invalid`.

### Closed answer lists

Use `check_answer_list: true` on a `coded` or `ordinal` value when the row's main concept represents a question. Projection checks the final answer concept in `value_as_concept_id` after any source code mapping.

```yaml
value:
  kind: coded
  source: {role: answer}
  mapping:
    code_map:
      - {code: "Y", concept: observations.yes_no_answers.yes}
  check_answer_list: true
```

The oracle supplies the closed list of `Has Answer` targets as a `frozenset[int]`, returns `None` for a question with no closed list, or returns `CheckStatus.deferred` if it cannot resolve the list. The runtime caches resolved lookups for each question. A known closed list rejects any answer it excludes and withholds the row with status `invalid`. A question without a closed list passes. An unresolved lookup or a missing oracle records a deferred check and allows the row to be emitted.

If a compiled shape enables the check and you supply an oracle, runtime construction requires the oracle to implement `closed_answer_concept_ids()`.

The result records this as an `answer_list` check with `origin: shape`. Its `concept_id` is the answer ID and its `reference` contains the question ID as text.

### CDM column domains

Projection also checks every emitted concept column that has an `fkDomain` in the OMOP CDM 5.4.3 field specification. The row's CDM table and column determine the domain. For example, `measurement.unit_concept_id` requires a standard Unit concept, and `condition_occurrence.condition_status_concept_id` requires a standard Condition Status concept. A column with a blank or `NA` domain has no CDM domain rule.

Binding checks apply the same rules to concepts known before any record is read: fixed concepts, mapped concepts and unit references. A failure there is an `invalid_column_concept` binding issue.

When emitting a row or link, projection checks the covered columns regardless of how their values were supplied. The supplied unit is checked before conversion, and the written unit is checked if conversion changes it. Results record these checks with `origin: cdm`. Concept `0` passes the CDM check without consulting the oracle. Without an oracle, nonzero concepts are reported as `deferred`. A failed CDM check makes the result `invalid` and withholds the affected row.

## Links

Use event fields for relationships the core CDM models directly, such as a measurement that describes a condition. Use `fact_relationship` for relationships such as one condition being due to another.

```yaml
links:
  - source_row: tumour_size
    target_row: diagnosis
    mechanism: measurement
  - source_row: note
    target_item: {role: related}
    target_table: condition_occurrence
    mechanism: observation
    when: {source: {context: link_it}, test: in, codes: ["yes"]}
```

The first link points at another row in the same shape. The second reads its target from the record as `{"table": ..., "id": ...}` or a `BoundRow`. The target can come from an earlier projection once the caller has assigned its CDM ID.

| Mechanism | Table of the source row | Columns written |
| --- | --- | --- |
| `measurement` | `measurement` | `measurement_event_id`, `meas_event_field_concept_id` |
| `observation` | `observation` | `observation_event_id`, `obs_event_field_concept_id` |
| `episode_event` | `episode_event` | `event_id`, `episode_event_field_concept_id` |
| `fact_relationship` | `condition_occurrence` | Two `fact_relationship` rows, one in each direction (see [Fact relationship links](#fact-relationship-links)) |

A link to a row in the same shape gives the target's row ID, such as `{"row": "diagnosis"}`. The loader inserts the target first and writes its new ID into the event column (see [Columns filled by the loader](projection.md#columns-filled-by-the-loader)).

If a required local target is suppressed or cannot be built, projection drops the source and records a `link_decision` with the target state. A failed target also produces a `missing_link_target` issue. Set `required_target: false` to keep the source row when its local target is unavailable. A missing bound target produces a `missing_link_target` issue and the source row is kept.

### Fact relationship links

Declare a positive integer `relationship_concept_id` for the direction from `source_row` to the target. The supported endpoint table is `condition_occurrence`. The example links a cause to a previously projected syndrome.

```yaml
links:
  - source_row: cause
    mechanism: fact_relationship
    relationship_concept_id: 44818878 # Due to of
    target_item: {role: syndrome}
    target_table: condition_occurrence
```

Declare `syndrome` in the shape's roles, bind it to a record key, and supply the syndrome as a `BoundRow("condition_occurrence", syndrome_id)` in that record. To link within one projection, use `target_row` with the local row name. A `when` predicate may gate either endpoint form.

For an active link, the oracle resolves the reverse relationship through the vocabulary's `RELATIONSHIP.reverse_relationship_id`. It supplies the endpoint IDs for `domain_concept_id_1` and `domain_concept_id_2` from the `DOMAIN` table. The endpoint tables determine which domains to look up. If the oracle or a lookup is unavailable, projection reports an `unresolved_link_vocabulary` issue and retains the clinical rows. That issue makes an otherwise successful result `partial` and the link emits no relationship rows.

`ProjectionResult.links` contains a `FactRelationshipLink` whose `rows` hold the two CDM row payloads, declared direction first. The reverse row swaps both endpoints and uses the reverse relationship concept. The payloads appear under `rows` on the serialized link. After assigning CDM IDs to the clinical rows, resolve each `LocalRow` reference and load both `fact_relationship` rows together.

## How a row is built

The runtime builds every row, then adds the links, then sets the status.

```mermaid
flowchart TD
    accTitle: How one row is built
    accDescr: The runtime decides whether to skip the row, reads and checks the main concept, fills the remaining columns, checks CDM concept domains and converts units.
    Skip["<b>1. Skip?</b><br/>suppress_when, a drop rule,<br/>or a skipped link target"] -->|no| Fail["<b>2. Fail?</b><br/>a fail rule"]
    Fail -->|no| Concept["<b>3. Concept</b><br/>read it, run constraints"]
    Concept -->|"passed or deferred"| Fill["<b>4. Fill</b><br/>date, visit, care site,<br/>value, derivations"]
    Fill --> Units["<b>5. CDM domains and units</b><br/>check concept columns, convert units,<br/>check the written unit and range"]
    Units --> Row(["Row fragment"])
    Skip -->|yes| Skipped(["Row skipped,<br/>decision recorded"])
    Fail -->|yes| Invalid(["invalid"])
    Concept -->|"a check failed"| Invalid
    Units -->|"a check failed"| Invalid
    Fill -->|"an input is missing<br/>or unreadable"| Issue(["Issue recorded"])
```

| Status | When |
| --- | --- |
| `invalid` | A value could not be read, a `fail` rule applied, or a constraint failed. |
| `partial` | A required row, derivation or link could not be completed, or no rows were produced and there are issues. |
| `suppressed` | No rows were produced, and every row was skipped by a rule. |
| `ok` | Everything required was produced. Issues in optional parts and `deferred` checks may still be listed. |

## Record values

A record is any mapping, including a pandas row. Values are read as follows:

| Input | Accepted |
| --- | --- |
| Blank | `None`, blank text, float NaN, pandas `NA` and `NaT`, NumPy `NaT` |
| Concept IDs and other integers | Integers, whole-number floats, or decimal text such as `"3024653"`. Booleans are rejected. |
| Numbers | Finite numbers, or text that parses to one |
| Source codes | Text as supplied (`" 1"` does not match `"1"`), whole numbers as text, booleans as `"true"` or `"false"` |
| Dates | `date`, `datetime`, or ISO `YYYY-MM-DD` text |

## Bindings

```python
ShapeBinding(
    shape="criteria_gate_condition",
    roles={"concept": "stroke_concept", "answer": "stroke"},
    context={},
    codes={"yes": ("1",), "no": ("0",)},
)
```

Each entry in `roles` and `context` supplies either a record key or a fixed registry concept. `codes` lists the source codes for each code group.

```yaml
shape: numeric_measurement_with_context_unit
roles: {concept: measurement_concept, value: height}
context:
  unit: {fixed: {concept: measurements_numeric.body_size_units.inch}}
```

The fixed concept reference names an exact member in the runtime registry using `value_set.unit.label`. A binding for a source that records units can use `context: {unit: reported_unit}` with a concept ID in the record's `reported_unit` field. Both bindings use the same shape and its unit policy. The result's `fixed_inputs` lists each fixed input read, with its namespace, name, reference and resolved concept ID. If the shape converts a measurement, the fixed input still records the supplied unit ID.

Fixed concepts can supply the row concept, unit, operator, or a coded or ordinal value that takes a concept ID directly. Every use of that input must be a concept position. Numeric values and source codes used as map keys need record keys.

`runtime.check_binding(binding)` returns every problem with a binding, and `project()` raises `BindingError` if there are any:

| Issue | Meaning |
| --- | --- |
| `unknown_shape` | No shape has this name. |
| `unknown_role`, `unknown_context`, `unknown_code_group` | The binding names something the shape does not declare. |
| `unbound_role`, `unbound_context`, `unbound_code_group` | The shape needs something the binding does not supply. |
| `ambiguous_code` | A code appears in more than one code group. |
| `unresolved_fixed_concept` | A fixed reference does not resolve to a positive exact member in the runtime registry. |
| `fixed_input_requires_concept_position` | A fixed concept supplies an input that is unused or used outside a concept position. |
| `invalid_column_concept` | A static or fixed concept fails a CDM column domain or standardness check. The issue names the row and column and includes the check. |

Save a binding with `binding.model_dump_json()` and load it with `ShapeBinding.model_validate_json(...)`.

## Catalogues and layers

```python
runtime = ShapeRuntime.from_yaml_paths(["network.yaml", "site.yaml"])
```

The packaged shapes load first, then each file in the order given. A shape in a later file replaces the whole shape with the same name. Each file holds a `shapes:` list. `runtime.names()` lists the shapes in use, and each result's `shape_source` gives the file its shape came from.

Every shape is checked against the registry and the CDM profiles when it is loaded. `ShapeLoadError.errors` lists each problem with its file and field path:

```text
site.yaml: shapes.body_weight.rows.weight.value.unit.canonical: unknown exact concept 'measurements_numeric.body_size_units.kgs'
```

Editors can validate shapes against the [JSON schema](schemas/omop_shape.schema.json). Run `omop-semantics gen-models` to regenerate it.

## Packaged shapes

| Shape | Use |
| --- | --- |
| `presence` | An observation that a concept applies. |
| `criteria_gate_condition` | A condition recorded only when a yes/no answer is yes. Needs `yes` and `no` code groups. |
| `yes_no_observation` | A yes/no answer stored as an observation value. Needs `yes` and `no` code groups. |
| `coded_measurement` | A measurement with a coded result. |
| `numeric_measurement` | A measurement with a number. |
| `numeric_measurement_with_context_unit` | A measurement with a number and a unit. |
| `numeric_measurement_with_operator` | A measurement with a number, unit, operator and optional reference range. |
| `partial_date_observation` | An observation holding a year, a year and month, or a full date. |
| `condition_with_status_role` | A condition with an optional status given as a registry label. |
