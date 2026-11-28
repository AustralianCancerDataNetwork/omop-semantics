# Worked examples

Run these examples from the repository root. Load the packaged shapes and the two site shapes in [`examples/projection_shapes.yaml`](examples/projection_shapes.yaml). The runtime also takes the site's diagnosis status codes, which a pipeline can read from its source-to-concept map.

```python
from omop_semantics.projection import ShapeBinding, ShapeRuntime

runtime = ShapeRuntime.from_yaml_paths(
    ["docs/examples/projection_shapes.yaml"],
    external_maps={"diagnosis-status": {"principal": 32902, "secondary": 32908}},
)
```

## 1. Stroke screening

A form asks whether the participant has had a stroke. Use `criteria_gate_condition` to produce a condition on a yes answer. This form stores yes as `"1"` and no as `"0"`, so put those codes in the binding.

```python
gate = ShapeBinding(
    shape="criteria_gate_condition",
    roles={"concept": "stroke_concept", "answer": "stroke"},
    codes={"yes": ("1",), "no": ("0",)},
)
runtime.project(gate, {"stroke_concept": 381316, "stroke": "1"})
```

Concept 381316 is Cerebrovascular accident.

| `stroke` | Status | Rows | Decision or issue |
| --- | --- | --- | --- |
| `"1"` | `ok` | `condition_occurrence` with `condition_concept_id` 381316 | — |
| `"0"` | `suppressed` | none | `drop` with source code `"0"` |
| blank | `suppressed` | none | `drop` with reason `missing` |
| `"9"` | `invalid` | none | `fail` with reason `mapping_failed` and a `special_value_failed` issue |

The condition row comes back with a `deferred` domain check. Supply a vocabulary oracle to verify that the concept belongs to the Condition domain. See [constraints](projection-authoring.md#constraints).

The packaged shape leaves the event date unset. To supply one, copy the shape into a site file under the same name and give the condition row an [event date source](projection-authoring.md#dates-visits-and-care-sites).

## 2. Body weight in kilograms or pounds

A clinic records weights in kilograms or pounds. The `body_weight` shape accepts units from the body-size set and converts pounds to kilograms for storage.

```yaml
- name: body_weight
  version: "1"
  roles: [concept, value]
  context: [unit, visit_date, visit]
  rows:
    - id: weight
      profile: measurement_numeric_with_unit
      concept: {role: concept}
      constraints:
        - {kind: domain, reference: Measurement}
      value:
        kind: numeric_with_unit
        source: {role: value}
        unit:
          source: {context: unit}
          allowed: measurements_numeric.body_size_units
          canonical: measurements_numeric.body_size_units.kg
          conversions:
            - {unit: measurements_numeric.body_size_units.lb, factor: 0.45359237}
      context:
        event_date:
          - source: {context: visit_date}
        visit: {context: visit}
```

Bind the weight, unit and visit fields to the clinic's columns.

```python
weight = ShapeBinding(
    shape="body_weight",
    roles={"concept": "weight_concept", "value": "weight"},
    context={"unit": "weight_unit", "visit_date": "visit_date", "visit": "visit_id"},
)
runtime.project(weight, {
    "weight_concept": 3025315,   # Body weight (LOINC 29463-7)
    "weight": 160,
    "weight_unit": 8739,         # pound
    "visit_date": "2026-03-04",
    "visit_id": 1207,
})
```

| `weight` | `weight_unit` | Status | `value_as_number` | `unit_concept_id` |
| --- | --- | --- | --- | --- |
| 72.5 | 9529 (kg) | `ok` | 72.5 | 9529 |
| 160 | 8739 (lb) | `ok` | 72.57477920000001 | 9529 |
| 172 | 8582 (cm) | `invalid` | — | — |

Both projected measurements use `measurement_date` 2026-03-04 and `visit_occurrence_id` 1207.

Centimetres pass the `allowed` check because they are in the body-size set. The shape gives no conversion from centimetres to kilograms, so `172 cm` produces an `invalid_input` issue on `unit_concept_id`. Apply any rounding required by the warehouse in the loader.

## 3. A diagnosis with its tumour size

The shape for the [diagnosis form](projection.md) defines two rows. The `condition_with_status` profile has a slot for diagnosis status, and the `measurement_numeric_with_unit` profile holds the tumour size and its unit.

```yaml
- name: cancer_diagnosis_with_tumour_size
  version: "1"
  roles: [diagnosis, size_test, size]
  context: [diagnosis_date, visit_date, visit, status, size_unit]
  optional_context: [diagnosis_date, status]
  rows:
    - id: diagnosis
      profile: condition_with_status
      concept: {role: diagnosis}
      constraints:
        - {kind: domain, reference: Condition}
      value: {kind: presence}
      context:
        event_date:
          - source: {context: diagnosis_date}
          - source: {context: visit_date}
        visit: {context: visit}
      derivations:
        - target_slot: condition_status_concept_id
          source: {context: status}
          when: {source: {context: status}, test: answered}
          mapping: {external_map: diagnosis-status}
    - id: tumour_size
      profile: measurement_numeric_with_unit
      concept: {role: size_test}
      required: false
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
    - source_row: tumour_size
      target_row: diagnosis
      mechanism: measurement
```

Both rows take the first available date, starting with the diagnosis date. The status derivation looks up a supplied code in the site's `diagnosis-status` map.

A source that never records a diagnosis date or status can leave those keys out of its binding because they are in `optional_context`. Setting `required: false` on `tumour_size` lets the diagnosis stand when the size is blank.

```python
diagnosis = ShapeBinding(
    shape="cancer_diagnosis_with_tumour_size",
    roles={"diagnosis": "dx_concept", "size_test": "size_concept", "size": "tumour_size"},
    context={
        "diagnosis_date": "dx_date",
        "visit_date": "visit_date",
        "visit": "visit_id",
        "status": "dx_status",
        "size_unit": "size_unit",
    },
)
result = runtime.project(diagnosis, {
    "dx_concept": 4112853,      # Malignant tumor of breast
    "dx_date": "2026-02-11",
    "visit_date": "2026-03-04",
    "visit_id": 1207,
    "dx_status": "principal",
    "size_concept": 3018102,    # Size Tumor (LOINC 21889-1)
    "tumour_size": 2.4,
    "size_unit": 8582,          # centimetre
})
```

`result.to_dict()` includes the two rows, their link and the external map digest. The status is `ok`.

```json
{
  "maps": {"diagnosis-status": "cc144e10948e8f6bc935aaf9666d94d58e749cb3d3a79a135c9b6be3ff9511ce"},
  "rows": [
    {
      "row_id": "diagnosis",
      "cdm_table": "condition_occurrence",
      "fields": {
        "condition_concept_id": 4112853,
        "condition_start_date": "2026-02-11",
        "visit_occurrence_id": 1207,
        "condition_status_concept_id": 32902
      }
    },
    {
      "row_id": "tumour_size",
      "cdm_table": "measurement",
      "fields": {
        "measurement_concept_id": 3018102,
        "measurement_date": "2026-02-11",
        "visit_occurrence_id": 1207,
        "value_as_number": 2.4,
        "unit_concept_id": 8582
      }
    }
  ],
  "links": [
    {
      "source": "tumour_size",
      "target": {"row": "diagnosis"},
      "mechanism": "measurement",
      "fields": {
        "measurement_event_id": {"row": "diagnosis"},
        "meas_event_field_concept_id": 1147127
      }
    }
  ]
}
```

The SHA-256 digest under `maps` identifies the contents of the status map used for this record.

### Writing the link

The `measurement` link mechanism declares two fields on the measurement row. The target in the result, `{"row": "diagnosis"}`, refers to the projected condition by name. The loader uses the condition's assigned ID to fill `measurement_event_id`.

```mermaid
flowchart LR
    accTitle: Linking a measurement to an inserted condition
    accDescr: The loader inserts the condition row and gets its ID. It then writes that ID into measurement_event_id, and the field concept 1147127 into meas_event_field_concept_id, before inserting the measurement.
    Cond["Insert the <b>diagnosis</b> row<br/>condition_occurrence_id = 88001"] --> Fill["Fill the link on <b>tumour_size</b><br/>measurement_event_id = 88001<br/>meas_event_field_concept_id = 1147127"]
    Fill --> Meas["Insert the <b>tumour_size</b> row"]
```

The target table determines the registered field concept. Here `meas_event_field_concept_id` is 1147127, which identifies `measurement_event_id` as a `condition_occurrence_id`.

### Missing date and tumour size

Use the same binding for a record with a blank diagnosis date, an unmapped status and no tumour size.

```python
runtime.project(diagnosis, {
    "dx_concept": 4112853,
    "dx_date": "",                 # blank
    "visit_date": "2026-03-04",
    "visit_id": 1207,
    "dx_status": "provisional",    # not in the status map
    "size_concept": 3018102,
    "tumour_size": None,           # not recorded
    "size_unit": 8582,
})
```

| Field or row | Result |
| --- | --- |
| `condition_start_date` | Falls back to the visit date, 2026-03-04 |
| `condition_status_concept_id` | Unset, with an `unmapped_code` issue for `provisional` |
| `tumour_size` | No measurement or link, with a `missing_input` issue on `value_as_number` |

The result is `ok` because the diagnosis could be projected and the two issues concern optional fields or rows.

## 4. A registry extract

A hospital cancer registry has different column names and supplies the size and unit as text. Bind those columns to the same diagnosis shape.

```python
registry = ShapeBinding(
    shape="cancer_diagnosis_with_tumour_size",
    roles={"diagnosis": "PRIMARY_SITE_CONCEPT", "size_test": "TSIZE_CONCEPT", "size": "TSIZE_CM"},
    context={
        "diagnosis_date": "DATE_DX",
        "visit_date": "DATE_ENCOUNTER",
        "visit": "ENCOUNTER_ID",
        "status": "DX_RANK",
        "size_unit": "TSIZE_UNIT",
    },
)
runtime.project(registry, {
    "PRIMARY_SITE_CONCEPT": 4112853,
    "DATE_DX": "2026-02-11",
    "DATE_ENCOUNTER": "2026-03-04",
    "ENCOUNTER_ID": 1207,
    "DX_RANK": "principal",
    "TSIZE_CONCEPT": 3018102,
    "TSIZE_CM": "2.4",
    "TSIZE_UNIT": "8582",
})
```

The row fields match those in the [diagnosis example](#3-a-diagnosis-with-its-tumour-size). Here the runtime reads `"2.4"` as a numeric value and `"8582"` as a concept ID. See [record values](projection-authoring.md#record-values) for the accepted formats.

## 5. Checking a binding

Call `check_binding()` when saving or reviewing a binding to catch problems before projecting any records. This binding spells `answer` as `answr` and puts `"1"` in both code groups.

```python
bad = ShapeBinding(
    shape="criteria_gate_condition",
    roles={"concept": "stroke_concept", "answr": "stroke"},
    codes={"yes": ("1",), "no": ("1", "0")},
)
runtime.check_binding(bad)
```

| Issue | Name | Meaning |
| --- | --- | --- |
| `unknown_role` | `answr` | No such role in the shape |
| `unbound_role` | `answer` | Required role has no source key |
| `ambiguous_code` | `1` | Code appears under both yes and no |

`runtime.project(bad, record)` raises `BindingError` with the same issues.

```text
binding for 'criteria_gate_condition': unknown_role 'answr', unbound_role 'answer', ambiguous_code '1'
```

Use `model_dump_json()` to save a binding with the source's other mapping files. Read it back with `model_validate_json()`.

```python
text = diagnosis.model_dump_json(indent=2)
assert ShapeBinding.model_validate_json(text) == diagnosis
```
