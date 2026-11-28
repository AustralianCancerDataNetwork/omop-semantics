# Authoring shapes

This page describes every part of a shape and binding, how a record becomes rows, and what each result means. For the reasons behind projection, see the [overview](projection.md). For complete shapes with real output, see the [worked examples](projection-examples.md).

## The parts of a shape

```mermaid
flowchart TD
    accTitle: The parts of a shape
    accDescr: A shape declares its inputs, then one or more rows and optional links. Each row has a CDM profile, a concept, a value, and optional constraints, context, derivations and special-value rules.
    Shape["<b>Shape</b><br/>name, version"] --> Inputs["<b>Inputs</b><br/>roles, context,<br/>code_groups"]
    Shape --> Row["<b>Row</b> (one or more)<br/>id, profile, concept, value"]
    Shape --> Links["<b>Links</b><br/>row to row, or<br/>row to an existing CDM row"]
    Row --> Constraints["constraints<br/>is the concept allowed?"]
    Row --> Context["context<br/>date, visit, care site"]
    Row --> Derivations["derivations<br/>fill an extra column<br/>from another input"]
    Row --> Rules["suppress_when and<br/>special_values<br/>when to skip or fail"]
```

```yaml
shapes:
  - name: cancer_diagnosis_with_tumour_size   # unique within the catalogue
    version: "1"                              # reported in every result
    roles: [diagnosis, size_test, size]       # clinical inputs
    context: [diagnosis_date, visit_date, visit, status, size_unit]
    optional_context: [diagnosis_date, status]
    rows: [...]
    links: [...]
```

| Field | Meaning |
| --- | --- |
| `name`, `version` | Identify the shape. Both appear in every result. |
| `roles` | Names for the clinical inputs: concepts and values. |
| `context` | Names for supporting inputs: dates, visit, care site, units, flags. |
| `optional_roles`, `optional_context` | Inputs a binding may leave out. They must also be listed in `roles` or `context`. |
| `code_groups` | Named groups of source codes (such as `yes` and `no`) that each binding fills in. |
| `rows` | One or more CDM rows. |
| `links` | Event links between rows. |
| `notes` | Free text for reviewers. |

Roles and context behave the same at runtime. The split tells a reader which inputs carry the clinical meaning.

## Inputs

Everywhere a shape reads a value, it names an input:

```yaml
source: {role: size}               # a role
source: {context: visit_date}      # a context input
```

The binding maps each name to a key in the record. The shape never sees the source's own column names.

## Rows

```yaml
- id: diagnosis
  profile: condition_with_status
  concept: {role: diagnosis}
  value: {kind: presence}
  required: true          # the default
```

| Field | Meaning |
| --- | --- |
| `id` | Names the row in results and links. |
| `profile` | A CDM profile from the registry, such as `measurement_numeric_with_unit`. It decides the table and which columns the row may fill. |
| `concept` | Either an input holding a concept ID, or a fixed registry concept written `value_set.unit.label`, such as `observations.yes_no_answers.yes`. |
| `value` | How the value columns are filled. See [value kinds](#value-kinds). |
| `required` | When `true`, a row that cannot be built makes the result `partial`. When `false`, the gap is reported as an issue and the result can still be `ok`. |

## Value kinds

The `kind` must suit the profile's value column.

| Kind | Writes | Example |
| --- | --- | --- |
| `presence` | nothing: the row's existence is the fact | `{kind: presence}` |
| `coded` | `value_as_concept_id`, from a concept ID or through a map | `{kind: coded, source: {role: answer}, mapping: {code_map: [{code: "Y", concept: observations.yes_no_answers.yes}]}}` |
| `ordinal` | `value_as_concept_id`, plus a one-based `value_rank` on the row | `coded`, with `order: [condition_modifiers.tumor_grade.grade_1, ...]` |
| `numeric` | `value_as_number`, and optionally `operator_concept_id` | `{kind: numeric, source: {role: value}}` |
| `numeric_from_code` | `value_as_number`, from a code | `{kind: numeric_from_code, source: {role: score}, mapping: {code_map: [{code: mild, number: 1}]}}` |
| `numeric_with_unit` | `value_as_number` and `unit_concept_id`, with optional operator and reference range | see below |
| `partial_date` | `value_as_string` as `YYYY`, `YYYY-MM` or `YYYY-MM-DD` | `{kind: partial_date, year: {role: year}, month: {role: month}}` |

A `numeric_with_unit` value can restrict and convert units:

```yaml
value:
  kind: numeric_with_unit
  source: {role: value}
  unit:
    source: {context: unit}
    allowed: measurements_numeric.body_size_units      # any other unit is invalid
    canonical: measurements_numeric.body_size_units.kg # store this unit
    conversions:
      - {unit: measurements_numeric.body_size_units.lb, factor: 0.45359237}
  operator: {role: operator}           # optional; needs an operator column
  range_low: {context: range_low}      # optional; converted with the value
  range_high: {context: range_high}
```

A converted value is `value × factor + offset`. A unit that is allowed but has no conversion to the canonical unit is invalid. An `ordinal` order declares its scale in the shape, because the order depends on the scale, not the source.

## Code maps

A map turns a source code into a concept ID or a number.

| Map | Source codes are | Use it when |
| --- | --- | --- |
| `code_map: [{code: "2", concept: value_set.unit.label}]` | listed inline in the shape | the codes are part of the shape's definition |
| `external_map: diagnosis-status` | in a map passed to the runtime | the codes belong to the site, such as an STCM |
| `binding_codes: [{codes_from: yes, concept: ...}]` | supplied by each binding's code groups | the meaning is fixed but each source codes it differently |
| `registry_labels: value_set.unit` | the registry's own labels, such as `primary_diagnosis` | the source has already been recoded to registry labels |

External maps are loaded by the caller and passed by name:

```python
ShapeRuntime.from_yaml_paths(
    ["site.yaml"],
    external_maps={"diagnosis-status": {"principal": 32902, "secondary": 32908}},
)
```

Each result lists every external map it used, with a SHA-256 digest of the map's contents. Registry labels are a source contract: renaming a label changes what a source must send.

## Conditions on answers

Several parts of a shape take a condition on an input. There are four tests:

```yaml
when: {source: {role: answer}, test: in, codes: ["1", "2"]}
when: {source: {role: answer}, test: not_in, codes_from: [yes, no]}
when: {source: {context: status}, test: answered}
when: {source: {context: status}, test: unanswered}
```

`codes` lists codes in the shape; `codes_from` uses the binding's code groups. Give one or the other.

## Skipping and failing rows

`suppress_when` skips a row when its condition holds. The result records a `drop` decision.

`special_values` handle answers that are not real values. The first rule whose condition holds applies:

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
| `drop` | Skip the row, and record the reason. |
| `fail` | Make the result `invalid`, and record the reason. |
| `keep_as_value` | Keep the row, and write the named fallback concept from the [unknowns catalogue](unknowns.md) as its coded value. |

Reasons are `missing`, `mapping_failed`, `asked_unknown`, `not_asked` and `asked_declined`. They follow HL7 null flavours and the [FHIR data absent reasons](https://hl7.org/fhir/valueset-data-absent-reason.html).

## Derivations

A derivation fills one extra column of the row from another input:

```yaml
derivations:
  - target_slot: condition_status_concept_id
    source: {context: status}
    when: {source: {context: status}, test: answered}
    mapping: {external_map: diagnosis-status}
    required: false      # the default
```

The target must be an extra concept column or a numeric column of the profile. A derivation that fails leaves its column empty and records an issue, and the row is kept. With `required: true`, a missing or unmapped input makes the result `partial`, and an invalid input makes it `invalid`.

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

Event-date sources are tried in order. A source is skipped when its value is blank or its condition does not hold. If none gives a date, the row is incomplete. A malformed date is invalid. Visit and care-site inputs are positive integer IDs. Each needs the matching column in the profile.

## Constraints

Constraints check the row's concept.

| Kind | Reference | Passes when the concept is |
| --- | --- | --- |
| `exact` | `value_set.unit.label` | that concept |
| `members` | `value_set.unit` | one of the unit's listed concepts |
| `descendants` | `value_set.unit` | below one of the unit's anchor concepts, and not below its exclusions |
| `composite` | `value_set.unit` | a listed concept, or below an anchor |
| `standard_only` | none | a standard concept |
| `domain` | an OMOP domain, such as `Condition` | in that domain |

Some checks need the vocabulary. Pass a `VocabularyOracle` to the runtime to answer them:

```python
class VocabularyOracle(Protocol):
    def is_descendant(self, concept_id: int, ancestor_id: int) -> bool: ...
    def is_standard(self, concept_id: int) -> bool: ...
    def domain_of(self, concept_id: int) -> str | None: ...
```

Without an oracle, a check that can be decided from the registry alone still runs. For example, a concept that is itself an anchor passes `descendants`. Any other check reports `deferred`, never `passed`. A failed check makes the result `invalid`.

## Links

A link fills a row's event columns so that it points at another row.

```yaml
links:
  - source_row: tumour_size      # the row that points
    target_row: diagnosis        # a row in the same shape
    mechanism: measurement
  - source_row: note
    target_item: {role: related} # or a row that already exists in the CDM
    target_table: condition_occurrence
    mechanism: observation
    when: {source: {context: link_it}, test: in, codes: ["yes"]}
```

| Mechanism | Source row table | Columns written |
| --- | --- | --- |
| `measurement` | `measurement` | `measurement_event_id`, `meas_event_field_concept_id` |
| `observation` | `observation` | `observation_event_id`, `obs_event_field_concept_id` |
| `episode_event` | `episode_event` | `event_id`, `episode_event_field_concept_id` |

A link to a row in the same shape returns the target's row name. The loader replaces it with the database ID ([example](projection-examples.md#writing-the-link)). A link to an existing row reads `{"table": ..., "id": ...}` or a `BoundRow` from the record.

When the target row was skipped on purpose, the link is skipped too, and a `link_decision` records it. By default the source row is skipped with it, because a tumour size without its diagnosis means nothing. Set `required_target: false` to keep the source row. A target that is missing for any other reason makes the result `partial`.

## How a record becomes rows

For each record, the runtime builds every row, then its links, then decides the status.

```mermaid
flowchart TD
    accTitle: How one row is built
    accDescr: The runtime first decides whether to skip the row. It then fails on a fail rule, reads and checks the concept, fills context, value and derivations, and converts units. Links are added after all rows.
    Skip["<b>1. Skip?</b><br/>suppress_when, a drop rule,<br/>or a skipped link target"] -->|no| Fail["<b>2. Fail?</b><br/>a fail rule"]
    Fail -->|no| Concept["<b>3. Concept</b><br/>read it, run constraints"]
    Concept -->|"passed or deferred"| Fill["<b>4. Fill</b><br/>date, visit, care site,<br/>value, derivations"]
    Fill --> Units["<b>5. Units</b><br/>convert, check the range"]
    Units --> Row(["Row fragment"])
    Skip -->|yes| Skipped(["Row skipped,<br/>decision recorded"])
    Fail -->|yes| Invalid(["invalid"])
    Concept -->|"a check failed"| Invalid
    Fill -->|"an input is missing<br/>or unreadable"| Issue(["Issue recorded"])
```

The status comes from what happened to the rows:

| Status | When |
| --- | --- |
| `invalid` | A value could not be read, a `fail` rule applied, or a constraint failed. |
| `partial` | A required row, derivation or link could not be completed, or nothing was produced and there are issues. |
| `suppressed` | No rows were produced, and every row was skipped on purpose. |
| `ok` | Everything required was produced. Issues in optional parts and `deferred` checks can still be present. |

## Record values

A record is any mapping, including a pandas row. Values are read as follows:

| Input | Accepted |
| --- | --- |
| Blank | `None`, blank text, float NaN, pandas `NA` and `NaT`, NumPy `NaT` |
| Concept IDs and other integers | integers, whole-number floats, or decimal text such as `"3024653"`. Booleans are rejected. |
| Numbers | finite numbers, or text that parses to one |
| Source codes | text as supplied (so `" 1"` is not `"1"`), whole numbers as text, booleans as `"true"` or `"false"` |
| Dates | `date`, `datetime`, or ISO `YYYY-MM-DD` text |

## Bindings

```python
ShapeBinding(
    shape="criteria_gate_condition",
    roles={"concept": "stroke_concept", "answer": "stroke"},  # role -> record key
    context={},                                               # context -> record key
    codes={"yes": ("1",), "no": ("0",)},                      # code group -> codes
)
```

`runtime.check_binding(binding)` returns every problem at once, and `project()` raises `BindingError` if there are any:

| Issue | Meaning |
| --- | --- |
| `unknown_shape` | No shape has this name. |
| `unknown_role`, `unknown_context`, `unknown_code_group` | The binding names something the shape does not declare. |
| `unbound_role`, `unbound_context`, `unbound_code_group` | The shape needs something the binding does not supply. |
| `ambiguous_code` | A code appears in more than one code group. |

Store a binding with `binding.model_dump_json()` and load it with `ShapeBinding.model_validate_json(...)`.

## Catalogues and layers

```python
runtime = ShapeRuntime.from_yaml_paths(["network.yaml", "site.yaml"])
```

The packaged shapes load first, then each file in order. A shape in a later file replaces the whole shape of the same name. Each file holds a `shapes:` list. `runtime.names()` lists the shapes in effect, and each result's `shape_source` says which file supplied its shape.

Loading checks every shape against the registry and the CDM profiles before any record is read. `ShapeLoadError.errors` lists every problem it found, with the file and the path to the field:

```text
site.yaml: shapes.body_weight.rows.weight.value.unit.canonical: unknown exact concept 'measurements_numeric.body_size_units.kgs'
```

Editors and tools can validate shapes with the [JSON schema](schemas/omop_shape.schema.json). `omop-semantics gen-models` regenerates it from the models.

## Packaged shapes

| Shape | For |
| --- | --- |
| `presence` | An observation that a concept applies. |
| `criteria_gate_condition` | A condition recorded only when a yes/no answer is yes. Needs `yes` and `no` code groups. |
| `yes_no_observation` | A yes/no answer stored as an observation value. Needs `yes` and `no` code groups. |
| `coded_measurement` | A measurement with a coded result. |
| `numeric_measurement` | A measurement with a number. |
| `numeric_measurement_with_context_unit` | A measurement with a number and a unit. |
| `numeric_measurement_with_operator` | As above, with an operator and an optional reference range. |
| `partial_date_observation` | An observation holding a year, year and month, or full date. |
| `condition_with_status_role` | A condition with an optional status in registry labels. |
