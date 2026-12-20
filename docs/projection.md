# Semantic projection

Semantic projection turns one source record into the OMOP rows it describes. This page uses a cancer diagnosis form to show what a projection produces, and what the result says when a record is incomplete. The [worked examples](projection-examples.md) cover more cases, and [Authoring shapes](projection-authoring.md) describes every field.

## Stability

!!! warning "Provisional in 1.x"
    `omop_semantics.projection` (shapes, `ShapeBinding`, `ShapeRuntime` and the
    result models) is **provisional**: it is outside the 1.x semantic-versioning
    promise and may change in a minor release. Several design questions are
    still open, and `ShapeBinding` may become a LinkML definition. Pin a minor
    version (`omop-semantics>=1.0,<1.1`) if
    you depend on it. The value-set runtime, `UNKNOWN`, links and the shipped
    concept IDs are stable.

Every projection returns one result per record:

```text
{status, rows: [{row_id, cdm_table, fields}], links, issues, decisions, fixed_inputs}
```

`rows` hold the clinical columns of each CDM row. `status`, `issues` and `decisions` account for anything that was not produced. The loader adds identifiers and writes the rows.

!!! note "Assumption: concepts are mapped first"
    Concept IDs come from a source-to-concept map, a grounding step, or a fixed registry concept supplied by the binding.

`fixed_inputs` records the fixed concepts used for the record. For example, a binding can supply a measurement's unit when the source has one unit for the entire field. [Authoring bindings](projection-authoring.md#bindings)

## Example: a cancer diagnosis form

A diagnosis form records the diagnosis, its date and status, and the size of the tumour. For patient A it produces a condition and a measurement, and the measurement points at the condition.

![Patient A's diagnosis, date and status fill a condition_occurrence row. The tumour size fills a measurement row that points at the condition.](img/projection_diagnosis_form.svg)

The shape `cancer_diagnosis_with_tumour_size` applies these rules:

| Area | Behaviour |
| --- | --- |
| Tables | The diagnosis goes in `condition_occurrence` and the tumour size in `measurement`. |
| Event date | Both rows use the date of diagnosis, or the visit date when the date of diagnosis is blank. |
| Visit | Both rows take the visit ID. |
| Status | The site's code list maps `principal` to 32902 (Primary diagnosis) and `secondary` to 32908 (Secondary diagnosis). Any other code leaves the status blank and raises an issue. |
| Tumour size | The number goes in `value_as_number` and its unit in `unit_concept_id`. The size is optional: a blank size gives no measurement. |
| Link | The measurement's `measurement_event_id` points at the condition, and `meas_event_field_concept_id` is 1147127 (`condition_occurrence_id`). |

The results for five records from the same form:

| Record | Status | Rows | Reason |
| --- | --- | --- | --- |
| A: complete | `ok` | condition, measurement and link | — |
| B: no date of diagnosis, no tumour size | `ok` | condition only, dated 4 March 2026 | The visit date replaces the date of diagnosis. The size is optional, so a `missing_input` issue records the gap. |
| C: status `provisional` | `ok` | condition without a status, measurement and link | `provisional` is not in the code list, so an `unmapped_code` issue names the status field. |
| D: no diagnosis concept | `partial` | none | The measurement is dropped because its required diagnosis could not be built. The issues are `missing_input` on the diagnosis and `missing_link_target` on the measurement. |
| E: date of diagnosis `11/02/2026` | `invalid` | none | Dates must be ISO `YYYY-MM-DD`, and a malformed date is treated as a data error. |

B and C are `ok` because everything the shape requires was produced, and their issues show what was left out. D is `partial`: the diagnosis could not be built, so the measurement that requires it is dropped. E is rejected, and both date fields carry an `invalid_input` issue.

## Using the shape for another source

A hospital cancer registry holds the same facts in an extract with different column names. It can use the same shape with its own binding:

| Shape input | REDCap form column | Registry extract column |
| --- | --- | --- |
| `diagnosis` | `dx_concept` | `PRIMARY_SITE_CONCEPT` |
| `size_test` | `size_concept` | `TSIZE_CONCEPT` |
| `size` | `tumour_size` | `TSIZE_CM` |
| `diagnosis_date` | `dx_date` | `DATE_DX` |
| `visit_date` | `visit_date` | `DATE_ENCOUNTER` |
| `visit` | `visit_id` | `ENCOUNTER_ID` |
| `status` | `dx_status` | `DX_RANK` |
| `size_unit` | `size_unit` | `TSIZE_UNIT` |

For patient A, both sources give identical rows. The date fallback, the status code list and the link are reviewed once in the shape. When a new source is added, the reviewer checks that its binding points at the right columns, for example that `DATE_DX` holds the date of diagnosis rather than the date the record was entered.

## Columns filled by the loader

A projected row holds the clinical columns. The loader fills the identifiers and any columns that depend on the load. For patient A's measurement:

| Column | Value | Filled by |
| --- | --- | --- |
| `measurement_id` | assigned on insert | loader |
| `person_id` | patient A | loader |
| `measurement_concept_id` | 3018102 (Size Tumor) | projection |
| `measurement_date` | 2026-02-11 | projection |
| `measurement_type_concept_id` | for example 32879 (Registry) | loader |
| `value_as_number` | 2.4 | projection |
| `unit_concept_id` | 8582 (centimeter) | projection |
| `visit_occurrence_id` | 1207 | projection, from the record |
| `measurement_event_id` | the new `condition_occurrence_id` | loader, from the link |
| `meas_event_field_concept_id` | 1147127 | projection |

The link names its target by row, as `{"row": "diagnosis"}`, because the condition has no ID until it is inserted. Insert the condition first, then write its new ID into `measurement_event_id`.

For a `fact_relationship` link, the loader uses the two row payloads in the result. It assigns IDs to both facts, resolves the local row references in the pair, then writes both directions to `fact_relationship`. If one fact was materialized by an earlier projection, its ID is supplied through the binding. [Authoring fact relationship links](projection-authoring.md#fact-relationship-links)

## Decisions and issues in the result

The result lists a decision or an issue for each row or field that was not produced. For a yes/no screening question, a "no" and an unanswered question both give no rows. The result records a `drop` decision with the code `0` for the first, and a `drop` decision with the reason `missing` for the second. An unexpected code such as `9` makes the result `invalid` (see [stroke screening](projection-examples.md#worked-example-1-a-stroke-screening-question)).

These records can be counted before loading, for example to see how many diagnoses arrived without a status and which codes they used. Each `unmapped_code` issue names the row and field, which shows where the code list needs another entry.

Each result also records the shape's version and source file, the registry version, and a digest of each code list it used. These show whether a later run used the same rules.

The result's `constraint_checks` distinguish CDM column rules (`origin: cdm`) from checks authored in the shape (`origin: shape`). CDM checks require a standard concept in the specified domain and withhold the row on failure. Concept `0` passes, and checks that need an unavailable oracle appear as `deferred`. [CDM column domains](projection-authoring.md#cdm-column-domains)

## Running a projection

The packaged `numeric_measurement` shape takes a measurement concept and a numeric result. Here the binding reads them from the record keys `spirometry/test` and `spirometry/result`. The runtime parses the result string `"2.25"` as a number.

```python
from omop_semantics.projection import ShapeBinding, ShapeRuntime

runtime = ShapeRuntime.from_yaml_paths()

binding = ShapeBinding(
    shape="numeric_measurement",
    roles={"concept": "spirometry/test", "value": "spirometry/result"},
)
result = runtime.project(
    binding,
    {"spirometry/test": 3024653, "spirometry/result": "2.25"},  # FEV1
)
```

`result.status` is `ok`. The following is `result.to_dict()["rows"]`.

```json
[
  {
    "row_id": "measurement",
    "profile": "measurement_numeric",
    "cdm_table": "measurement",
    "fields": {"measurement_concept_id": 3024653, "value_as_number": 2.25}
  }
]
```
