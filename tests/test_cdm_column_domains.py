import csv
import subprocess
import sys
from collections import Counter
from pathlib import Path

import pytest
from shape_fixtures import write_shapes

from omop_semantics.cdm_domains import CDM_COLUMN_DOMAINS
from omop_semantics.links import field_concept_id
from omop_semantics.profiles import ProjectionProfileRuntime
from omop_semantics.projection import (
    BindingError,
    BoundRow,
    CheckOrigin,
    CheckStatus,
    ShapeBinding,
    ShapeRuntime,
)
from omop_semantics.projection.models import ConceptDomain
from omop_semantics.runtime.default_valuesets import runtime as registry
from omop_semantics.schema.generated_models.omop_semantic_registry import OmopCdmProfile

ROOT = Path(__file__).resolve().parents[1]
SPEC = ROOT / "tests/fixtures/cdm_5_4_3/OMOP_CDMv5.4_Field_Level.csv"
HEIGHT = registry.measurements_numeric.body_size_measurements.height
UNITS = registry.measurements_numeric.body_size_units
WRONG_PERCENT = 4041099
CONDITION = 201826
CONDITION_STATUS = registry.condition_modifiers.condition_status.primary_diagnosis
MEASUREMENT = ShapeBinding(
    shape="numeric_measurement_with_context_unit",
    roles={"concept": "concept", "value": "value"},
    context={"unit": "unit"},
)
UNIT_REF = "measurements_numeric.body_size_units"
HEIGHT_REF = "measurements_numeric.body_size_measurements.height"
YES_REF = "observations.yes_no_answers.yes"


class Oracle:
    def __init__(self, domains, *, nonstandard=()):
        self.domains = domains
        self.nonstandard = set(nonstandard)
        self.domain_calls = Counter()
        self.standard_calls = Counter()

    def domain_of(self, concept_id):
        self.domain_calls[concept_id] += 1
        return self.domains.get(concept_id)

    def is_standard(self, concept_id):
        self.standard_calls[concept_id] += 1
        return concept_id in self.domains and concept_id not in self.nonstandard


def cdm_checks(result):
    return tuple(c for c in result.constraint_checks if c.origin == CheckOrigin.cdm)


def test_registry_matches_pinned_spec():
    with SPEC.open(encoding="utf-8-sig", newline="") as stream:
        expected = {
            (row["cdmTableName"].lower(), row["cdmFieldName"].lower()): tuple(
                part.strip() for part in row["fkDomain"].split(",")
            )
            for row in csv.DictReader(stream)
            if row["fkTableName"].upper() == "CONCEPT"
            and row["fkDomain"] not in {"", "NA"}
        }
    actual = {
        (table, column): domains
        for table, columns in CDM_COLUMN_DOMAINS.items()
        for column, domains in columns.items()
    }
    assert len(expected) == 40
    assert actual == expected
    assert {domain for domains in actual.values() for domain in domains} <= set(
        ConceptDomain
    )
    assert actual["episode", "episode_object_concept_id"] == ("Procedure", "Regimen")
    assert ("specimen", "unit_concept_id") not in actual


def test_generator_check():
    subprocess.run(
        [
            sys.executable,
            str(ROOT / "scripts/generate_cdm_column_domains.py"),
            "--check",
        ],
        check=True,
    )


@pytest.mark.parametrize(
    ("concept", "unit", "failed_slot"),
    [
        (HEIGHT, WRONG_PERCENT, "unit_concept_id"),
        (CONDITION, UNITS.inch, "measurement_concept_id"),
    ],
)
def test_cdm_mismatch_withholds_row(concept, unit, failed_slot):
    oracle = Oracle(
        {
            HEIGHT: "Measurement",
            UNITS.inch: "Unit",
            WRONG_PERCENT: "Observation",
            CONDITION: "Condition",
        }
    )
    runtime = ShapeRuntime.from_yaml_paths(oracle=oracle)
    result = runtime.project(
        MEASUREMENT, {"concept": concept, "value": 65, "unit": unit}
    )
    assert result.status == "invalid"
    assert not result.rows
    assert [
        (c.slot, c.status) for c in cdm_checks(result) if c.status == CheckStatus.failed
    ] == [(failed_slot, CheckStatus.failed)]
    assert UNITS.pct == 8554


def test_standardness_is_required_in_a_matching_domain():
    oracle = Oracle({HEIGHT: "Measurement", UNITS.inch: "Unit"}, nonstandard={HEIGHT})
    runtime = ShapeRuntime.from_yaml_paths(oracle=oracle)
    result = runtime.project(
        MEASUREMENT, {"concept": HEIGHT, "value": 65, "unit": UNITS.inch}
    )
    assert result.status == "invalid"
    assert not result.rows
    assert {c.slot: c.status for c in cdm_checks(result)} == {
        "measurement_concept_id": CheckStatus.failed,
        "unit_concept_id": CheckStatus.passed,
    }


def test_concept_zero_passes_without_an_oracle_lookup():
    oracle = Oracle({UNITS.inch: "Unit"})
    runtime = ShapeRuntime.from_yaml_paths(oracle=oracle)
    result = runtime.project(
        MEASUREMENT, {"concept": 0, "value": 65, "unit": UNITS.inch}
    )
    assert result.status == "ok"
    assert result.rows[0].fields["measurement_concept_id"] == 0
    assert [(c.concept_id, c.status) for c in cdm_checks(result)] == [
        (0, CheckStatus.passed),
        (UNITS.inch, CheckStatus.passed),
    ]
    assert oracle.domain_calls == oracle.standard_calls == {UNITS.inch: 1}


def measured_shape(name, *, concept=HEIGHT_REF, **policy):
    return {
        "name": name,
        "version": "1",
        "roles": ["value"],
        "context": ["unit"],
        "rows": [
            {
                "id": "height",
                "profile": "measurement_numeric_with_unit",
                "concept": concept,
                "value": {
                    "kind": "numeric_with_unit",
                    "source": {"role": "value"},
                    "unit": {"source": {"context": "unit"}, **policy},
                },
            }
        ],
    }


def measured_binding(shape, unit="unit"):
    return ShapeBinding.model_validate(
        {"shape": shape, "roles": {"value": "height"}, "context": {"unit": unit}}
    )


def test_no_oracle_reports_all_emitted_concepts_including_shape_and_binding_constants(
    tmp_path,
):
    shape = measured_shape("fixed_height")
    shape["rows"][0]["constraints"] = [{"kind": "standard_only"}]
    runtime = ShapeRuntime.from_yaml_paths([write_shapes(tmp_path, shape)])
    binding = measured_binding(
        "fixed_height", {"fixed": {"concept": f"{UNIT_REF}.inch"}}
    )
    result = runtime.project(binding, {"height": 65})
    assert result.status == "ok"
    assert [
        (c.origin, c.slot, c.concept_id, c.status) for c in result.constraint_checks
    ] == [
        (CheckOrigin.shape, "measurement_concept_id", HEIGHT, CheckStatus.deferred),
        (CheckOrigin.cdm, "measurement_concept_id", HEIGHT, CheckStatus.deferred),
        (CheckOrigin.cdm, "unit_concept_id", UNITS.inch, CheckStatus.deferred),
    ]


def test_bad_static_shape_is_checked_only_on_its_first_binding(tmp_path):
    bad = measured_shape("bad_height", concept=YES_REF)
    good = measured_shape("good_height")
    yes = registry.observations.yes_no_answers.yes
    oracle = Oracle({HEIGHT: "Measurement", UNITS.inch: "Unit", yes: "Meas Value"})
    runtime = ShapeRuntime.from_yaml_paths(
        [write_shapes(tmp_path, bad, good)], oracle=oracle
    )
    assert not oracle.domain_calls
    binding = measured_binding("good_height")
    assert runtime.project(binding, {"height": 64, "unit": UNITS.inch}).status == "ok"
    assert oracle.domain_calls == {HEIGHT: 1, UNITS.inch: 1}

    bad_binding = measured_binding("bad_height")
    issues = runtime.check_binding(bad_binding)
    assert len(issues) == 1
    assert issues[0].check.concept_id == yes
    with pytest.raises(BindingError, match="height.measurement_concept_id") as error:
        runtime.project(bad_binding, {})
    assert error.value.issues == issues
    assert runtime.project(binding, {"height": 65, "unit": UNITS.inch}).status == "ok"
    assert (
        oracle.domain_calls
        == oracle.standard_calls
        == {HEIGHT: 1, UNITS.inch: 1, yes: 1}
    )


def test_fixed_binding_checks_unit_early_and_records_valid_units_at_projection():
    yes = registry.observations.yes_no_answers.yes
    oracle = Oracle({HEIGHT: "Measurement", yes: "Meas Value", UNITS.inch: "Unit"})
    runtime = ShapeRuntime.from_yaml_paths(oracle=oracle)
    bad = MEASUREMENT.model_dump()
    bad["context"]["unit"] = {"fixed": {"concept": YES_REF}}
    with pytest.raises(BindingError, match="measurement.unit_concept_id"):
        runtime.project(ShapeBinding.model_validate(bad), {})
    assert oracle.domain_calls == {yes: 1}
    good = MEASUREMENT.model_dump()
    good["context"]["unit"] = {"fixed": {"concept": f"{UNIT_REF}.inch"}}
    binding = ShapeBinding.model_validate(good)
    assert not runtime.check_binding(binding)
    result = runtime.project(binding, {"concept": HEIGHT, "value": 65})
    assert [c.status for c in cdm_checks(result)] == [
        CheckStatus.passed,
        CheckStatus.passed,
    ]
    assert (
        oracle.domain_calls
        == oracle.standard_calls
        == {yes: 1, UNITS.inch: 1, HEIGHT: 1}
    )


def test_conversion_checks_supplied_and_written_units(tmp_path):
    shape = measured_shape(
        "converted",
        canonical=f"{UNIT_REF}.cm",
        conversions=[{"unit": f"{UNIT_REF}.inch", "factor": 2.54}],
    )
    oracle = Oracle({HEIGHT: "Measurement", UNITS.cm: "Unit", UNITS.inch: "Unit"})
    runtime = ShapeRuntime.from_yaml_paths(
        [write_shapes(tmp_path, shape)], oracle=oracle
    )
    result = runtime.project(
        measured_binding("converted"), {"height": 65, "unit": UNITS.inch}
    )
    assert result.status == "ok"
    assert result.rows[0].fields["unit_concept_id"] == UNITS.cm
    assert [
        c.concept_id for c in cdm_checks(result) if c.slot == "unit_concept_id"
    ] == [UNITS.inch, UNITS.cm]
    assert (
        oracle.domain_calls
        == oracle.standard_calls
        == {HEIGHT: 1, UNITS.inch: 1, UNITS.cm: 1}
    )


def test_external_map_checks_all_candidates_before_projecting(tmp_path):
    shape = {
        "name": "with_status",
        "version": "1",
        "roles": ["event", "status"],
        "rows": [
            {
                "id": "condition",
                "profile": "condition_with_status",
                "concept": {"role": "event"},
                "value": {"kind": "presence"},
                "derivations": [
                    {
                        "target_slot": "condition_status_concept_id",
                        "source": {"role": "status"},
                        "mapping": {"external_map": "status"},
                    }
                ],
            }
        ],
    }
    oracle = Oracle({CONDITION: "Condition", CONDITION_STATUS: "Condition Status"})
    runtime = ShapeRuntime.from_yaml_paths(
        [write_shapes(tmp_path, shape)],
        oracle=oracle,
        external_maps={"status": {"yes": CONDITION_STATUS, "wrong": CONDITION}},
    )
    binding = ShapeBinding(
        shape="with_status", roles={"event": "event", "status": "status"}
    )
    with pytest.raises(BindingError, match="condition_status_concept_id"):
        runtime.project(binding, {"event": CONDITION, "status": "yes"})


def test_episode_event_emits_a_metadata_check(tmp_path):
    episode_event = OmopCdmProfile.model_validate(
        {
            "name": "episode_event",
            "cdm_table": "episode_event",
            "concept_slot": "episode_event_field_concept_id",
        }
    )
    shape = {
        "name": "episode_link",
        "version": "1",
        "roles": ["field", "target"],
        "rows": [
            {
                "id": "event",
                "profile": "episode_event",
                "concept": {"role": "field"},
                "value": {"kind": "presence"},
            }
        ],
        "links": [
            {
                "source_row": "event",
                "mechanism": "episode_event",
                "target_item": {"role": "target"},
                "target_table": "condition_occurrence",
            }
        ],
    }
    field = field_concept_id("condition_occurrence")
    profiles = ProjectionProfileRuntime({"episode_event": episode_event})
    path = write_shapes(tmp_path, shape)
    binding = ShapeBinding(
        shape="episode_link", roles={"field": "field", "target": "target"}
    )
    record = {"field": field, "target": BoundRow("condition_occurrence", 1)}
    runtime = ShapeRuntime.from_yaml_paths(default_path=path, profiles=profiles)
    result = runtime.project(binding, record)
    assert len(result.links) == 1
    assert [(c.slot, c.reference, c.status) for c in cdm_checks(result)] == [
        ("episode_event_field_concept_id", "Metadata", CheckStatus.deferred)
    ]
    oracle = Oracle({field: "Condition"})
    runtime = ShapeRuntime.from_yaml_paths(
        default_path=path, profiles=profiles, oracle=oracle
    )
    with pytest.raises(BindingError, match="episode_event_field_concept_id"):
        runtime.project(binding, record)
