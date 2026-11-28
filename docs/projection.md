# Semantic projection

`ShapeRuntime` takes a source record with mapped concept IDs and fills in the fields for one or more OMOP rows.

## A diagnosis and a tumour measurement

| Field | Value |
| --- | --- |
| Diagnosis | Breast cancer (concept 4112853) |
| Date of diagnosis | 11 February 2026 |
| Visit date | 4 March 2026 |
| Diagnosis status | `principal` |
| Tumour size | 2.4 cm |

The diagnosis becomes a `condition_occurrence` row. The tumour size goes into `value_as_number` and `unit_concept_id` on a `measurement` row linked to that condition.

```mermaid
flowchart LR
    accTitle: OMOP rows from a cancer diagnosis form
    accDescr: Projection creates a condition row with a date and status. Modifier records link to that condition.
    subgraph form["Cancer diagnosis form"]
        direction TB
        Dx["Diagnosis<br/>breast cancer"]
        DxDate["Date of diagnosis<br/>2026-02-11"]
        Status["Diagnosis status<br/>principal"]
        Size["Tumour size<br/>2.4 cm"]
    end
    subgraph cdm["OMOP CDM"]
        direction TB
        Cond["<b>condition_occurrence</b><br/>condition_concept_id 4112853<br/>condition_start_date 2026-02-11<br/>condition_status_concept_id 32902"]
        Meas["<b>measurement</b><br/>measurement_concept_id 3018102<br/>value_as_number 2.4, unit 8582 (cm)<br/>measurement_date 2026-02-11<br/>measurement_event_id: the condition row"]
    end
    Dx --> Cond
    DxDate -->|"or the visit date<br/>if blank"| Cond
    Status -->|"site code map"| Cond
    Size --> Meas
```

Both rows reference the visit and use the diagnosis date, falling back to the visit date when the diagnosis date is blank. The site's status map supplies concept 32902 (Primary diagnosis) for `principal`.

A blank tumour size leaves just the diagnosis. An unmapped status also leaves the diagnosis in place, with its status field unset and an issue in the result.

## Sharing rules across sources

When sources follow common rules for dates, missing values and links, we can define a shared shape and a binding for each source.

| Input | What it contains |
| --- | --- |
| **Shape** | The rows to produce and the rules for filling their fields |
| **Binding** | The shape name, the source key for each input and any source-specific answer codes |
| **Record** | The values from one form response or extract row, including mapped concept IDs |

```mermaid
flowchart LR
    accTitle: Two sources use the same shape
    accDescr: Each source has its own binding for column names. Both use the same rules to populate condition and measurement rows.
    SourceA["Source A<br/>dx_date, tumour_size, ..."] --> B1["Binding A"]
    SourceB["Source B<br/>DATE_DX, TSIZE_CM, ..."] --> B2["Binding B"]
    B1 --> Shape["Shape<br/>cancer_diagnosis_with_tumour_size"]
    B2 --> Shape
    Shape --> Rows["condition_occurrence<br/>and measurement rows"]
```

Shapes and bindings combine with source mapping files. A data manager can review a rule such as the date fallback in the shape, then check that each binding points to the right date fields.

## Projection outputs

For each source record, `project()` returns a `ProjectionResult` with zero or more row fragments, links to other rows, and any checks, issues or decisions.

`ok` means the required rows and links were produced. `partial` means the result is incomplete, `suppressed` means the rules skipped all rows, and `invalid` means validation or a policy failed. The issues, decisions and checks identify the rows and fields involved.

## Where projection fits

Map source concepts to OMOP concept IDs before passing the record to projection. The loader supplies `person_id` and row IDs, resolves links between rows, and writes to the CDM.

```mermaid
flowchart LR
    accTitle: Projection in a mapping pipeline
    accDescr: Concept mapping supplies IDs to projection. The loader receives row fragments, assigns identifiers and writes the CDM rows.
    Source["Source data<br/>forms, extracts"] --> Map["Concept mapping"]
    Map --> Project["<b>Projection</b><br/>shape + binding + record"]
    Project --> Load["Loader<br/>person_id, row IDs,<br/>writes the CDM"]
```

The runtime evaluates the rules in memory. With a fixed catalogue, maps and vocabulary, the same binding and record give the same result. You can test the rules with fixtures.

## Spirometry example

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

The full result records the shape's version and source, the registry version, and the digest of each external map it consulted.

- The [worked examples](projection-examples.md) cover screening questions, unit conversions, linked rows, a second source and binding errors.
- See [Authoring shapes](projection-authoring.md) for shape fields, row construction and result statuses.
