"""Keep the results shown in docs/projection*.md true."""

from pathlib import Path

import pytest

from omop_semantics.projection import BindingError, ShapeBinding, ShapeRuntime

DOCS = Path(__file__).parents[1] / "docs"
STATUS_MAP = {"principal": 32902, "secondary": 32908}


@pytest.fixture(scope="module")
def runtime():
    return ShapeRuntime.from_yaml_paths(
        [DOCS / "examples" / "projection_shapes.yaml"],
        external_maps={"diagnosis-status": STATUS_MAP},
    )


def _fields(result):
    return [dict(row.fields) for row in result.rows]


def test_overview_quick_start():
    result = ShapeRuntime.from_yaml_paths().project(
        ShapeBinding(
            shape="numeric_measurement",
            roles={"concept": "spirometry/test", "value": "spirometry/result"},
        ),
        {"spirometry/test": 3024653, "spirometry/result": "2.25"},
    )
    assert result.status == "ok"
    assert _fields(result) == [
        {"measurement_concept_id": 3024653, "value_as_number": 2.25}
    ]


GATE = ShapeBinding(
    shape="criteria_gate_condition",
    roles={"concept": "stroke_concept", "answer": "stroke"},
    codes={"yes": ("1",), "no": ("0",)},
)


@pytest.mark.parametrize(
    ("answer", "status", "decision", "issues"),
    [
        ("1", "ok", None, []),
        ("0", "suppressed", ("drop", "0", None), []),
        (None, "suppressed", ("drop", None, "missing"), []),
        ("9", "invalid", ("fail", "9", "mapping_failed"), ["special_value_failed"]),
    ],
)
def test_example_1_yes_no_gate(runtime, answer, status, decision, issues):
    record = {"stroke_concept": 381316}
    if answer is not None:
        record["stroke"] = answer
    result = runtime.project(GATE, record)
    assert result.status == status
    assert _fields(result) == (
        [{"condition_concept_id": 381316}] if status == "ok" else []
    )
    decisions = [(d.mode, d.source_code, d.reason) for d in result.value_decisions]
    assert decisions == ([decision] if decision else [])
    assert [issue.code for issue in result.issues] == issues
    if status == "ok":
        assert [(check.origin, check.status) for check in result.constraint_checks] == [
            ("shape", "deferred"),
            ("cdm", "deferred"),
        ]


WEIGHT = ShapeBinding(
    shape="body_weight",
    roles={"concept": "weight_concept", "value": "weight"},
    context={"unit": "weight_unit", "visit_date": "visit_date", "visit": "visit_id"},
)


@pytest.mark.parametrize(
    ("weight", "unit", "status", "value"),
    [
        (72.5, 9529, "ok", 72.5),
        (160, 8739, "ok", 72.57477920000001),
        (172, 8582, "invalid", None),
    ],
)
def test_example_2_body_weight(runtime, weight, unit, status, value):
    result = runtime.project(
        WEIGHT,
        {
            "weight_concept": 3025315,
            "weight": weight,
            "weight_unit": unit,
            "visit_date": "2026-03-04",
            "visit_id": 1207,
        },
    )
    assert result.status == status
    if value is None:
        assert result.rows == ()
        assert [(i.slot, i.code) for i in result.issues] == [
            ("unit_concept_id", "invalid_input")
        ]
    else:
        assert result.to_dict()["rows"][0]["fields"] == {
            "measurement_concept_id": 3025315,
            "measurement_date": "2026-03-04",
            "visit_occurrence_id": 1207,
            "value_as_number": value,
            "unit_concept_id": 9529,
        }


DIAGNOSIS = ShapeBinding(
    shape="cancer_diagnosis_with_tumour_size",
    roles={
        "diagnosis": "dx_concept",
        "size_test": "size_concept",
        "size": "tumour_size",
    },
    context={
        "diagnosis_date": "dx_date",
        "visit_date": "visit_date",
        "visit": "visit_id",
        "status": "dx_status",
        "size_unit": "size_unit",
    },
)
FULL_RECORD = {
    "dx_concept": 4112853,
    "dx_date": "2026-02-11",
    "visit_date": "2026-03-04",
    "visit_id": 1207,
    "dx_status": "principal",
    "size_concept": 3018102,
    "tumour_size": 2.4,
    "size_unit": 8582,
}
EXPECTED_ROWS = [
    {
        "condition_concept_id": 4112853,
        "condition_start_date": "2026-02-11",
        "visit_occurrence_id": 1207,
        "condition_status_concept_id": 32902,
    },
    {
        "measurement_concept_id": 3018102,
        "measurement_date": "2026-02-11",
        "visit_occurrence_id": 1207,
        "value_as_number": 2.4,
        "unit_concept_id": 8582,
    },
]


def test_example_3_diagnosis_with_linked_tumour_size(runtime):
    bundle = runtime.project(DIAGNOSIS, FULL_RECORD).to_dict()
    assert bundle["status"] == "ok"
    assert [row["fields"] for row in bundle["rows"]] == EXPECTED_ROWS
    assert bundle["maps"] == {
        "diagnosis-status": "cc144e10948e8f6bc935aaf9666d94d58e749cb3d3a79a135c9b6be3ff9511ce"
    }
    assert [(link["source"], link["fields"]) for link in bundle["links"]] == [
        (
            "tumour_size",
            {
                "measurement_event_id": {"row": "diagnosis"},
                "meas_event_field_concept_id": 1147127,
            },
        )
    ]


@pytest.mark.parametrize(
    ("change", "status", "row_ids", "link_count", "issues"),
    [
        ({}, "ok", ["diagnosis", "tumour_size"], 1, []),
        (
            {"dx_date": "", "tumour_size": None},
            "ok",
            ["diagnosis"],
            0,
            [("tumour_size", "value_as_number", "missing_input")],
        ),
        (
            {"dx_status": "provisional"},
            "ok",
            ["diagnosis", "tumour_size"],
            1,
            [("diagnosis", "condition_status_concept_id", "unmapped_code")],
        ),
        (
            {"dx_concept": None},
            "partial",
            [],
            0,
            [
                ("diagnosis", "condition_concept_id", "missing_input"),
                ("tumour_size", "measurement_event_id", "missing_link_target"),
            ],
        ),
        (
            {"dx_date": "11/02/2026"},
            "invalid",
            [],
            0,
            [
                ("diagnosis", "condition_start_date", "invalid_input"),
                ("tumour_size", "measurement_date", "invalid_input"),
            ],
        ),
    ],
    ids=["A", "B", "C", "D", "E"],
)
def test_overview_five_records(runtime, change, status, row_ids, link_count, issues):
    result = runtime.project(DIAGNOSIS, FULL_RECORD | change)
    assert result.status == status
    assert [row.row_id for row in result.rows] == row_ids
    assert len(result.links) == link_count
    assert [(i.row, i.slot, i.code) for i in result.issues] == issues
    assert result.to_dict()["link_decisions"] == (
        [
            {
                "source": "tumour_size",
                "target": "diagnosis",
                "suppressed_source": True,
                "target_state": "failed",
            }
        ]
        if change == {"dx_concept": None}
        else []
    )
    if change == {"dx_date": "", "tumour_size": None}:
        assert result.rows[0].fields["condition_start_date"].isoformat() == "2026-03-04"


def test_example_4_second_source_gives_identical_rows(runtime):
    registry = ShapeBinding(
        shape="cancer_diagnosis_with_tumour_size",
        roles={
            "diagnosis": "PRIMARY_SITE_CONCEPT",
            "size_test": "TSIZE_CONCEPT",
            "size": "TSIZE_CM",
        },
        context={
            "diagnosis_date": "DATE_DX",
            "visit_date": "DATE_ENCOUNTER",
            "visit": "ENCOUNTER_ID",
            "status": "DX_RANK",
            "size_unit": "TSIZE_UNIT",
        },
    )
    result = runtime.project(
        registry,
        {
            "PRIMARY_SITE_CONCEPT": 4112853,
            "DATE_DX": "2026-02-11",
            "DATE_ENCOUNTER": "2026-03-04",
            "ENCOUNTER_ID": 1207,
            "DX_RANK": "principal",
            "TSIZE_CONCEPT": 3018102,
            "TSIZE_CM": "2.4",
            "TSIZE_UNIT": "8582",
        },
    )
    assert result.status == "ok"
    assert [row["fields"] for row in result.to_dict()["rows"]] == EXPECTED_ROWS


def test_example_5_wiring_mistakes(runtime):
    bad = ShapeBinding(
        shape="criteria_gate_condition",
        roles={"concept": "stroke_concept", "answr": "stroke"},
        codes={"yes": ("1",), "no": ("1", "0")},
    )
    assert [(i.code, i.name) for i in runtime.check_binding(bad)] == [
        ("unknown_role", "answr"),
        ("unbound_role", "answer"),
        ("ambiguous_code", "1"),
    ]
    with pytest.raises(BindingError) as error:
        runtime.project(bad, {})
    assert str(error.value) == (
        "binding for 'criteria_gate_condition': "
        "unknown_role 'answr', unbound_role 'answer', ambiguous_code '1'"
    )
    text = DIAGNOSIS.model_dump_json(indent=2)
    assert ShapeBinding.model_validate_json(text) == DIAGNOSIS
