from __future__ import annotations

import pytest

from omop_semantics import INSTANCE_DIR
from omop_semantics.profiles import ProjectedOutputRow
from omop_semantics.runtime import OmopSemanticEngine


def test_projection_profile_runtime_exposes_extended_profile_slots() -> None:
    engine = OmopSemanticEngine.from_yaml_paths(
        registry_paths=[INSTANCE_DIR / "demographic.yaml"],
        profile_paths=[],
    )

    assert engine.projection_profiles is not None

    profile = engine.projection_profiles.get("measurement_numeric_with_operator")
    assert profile.cdm_table == "measurement"
    assert profile.concept_slot == "measurement_concept_id"
    assert profile.value_slot == "value_as_number"
    assert profile.unit_slot == "unit_concept_id"
    assert profile.operator_slot == "operator_concept_id"
    assert profile.allows_slot("measurement_concept_id")
    assert profile.allows_slot("value_as_number")
    assert profile.allows_slot("unit_concept_id")
    assert profile.allows_slot("operator_concept_id")
    assert not profile.allows_slot("not_a_slot")


def test_runtime_template_exposes_projection_profile() -> None:
    engine = OmopSemanticEngine.from_yaml_paths(
        registry_paths=[INSTANCE_DIR / "demographic.yaml"],
        profile_paths=[],
    )

    tpl = engine.registry_runtime.get_runtime("Language spoken")
    profile = tpl.projection_profile

    assert profile.name == "observation_coded"
    assert profile.cdm_table == "observation"
    assert profile.concept_slot == "observation_concept_id"
    assert profile.value_slot == "value_as_concept_id"


def test_projected_output_row_validates_profile_slots() -> None:
    engine = OmopSemanticEngine.from_yaml_paths(
        registry_paths=[INSTANCE_DIR / "demographic.yaml"],
        profile_paths=[],
    )

    profile = engine.projection_profiles.get("measurement_numeric_with_operator")
    row = ProjectedOutputRow(
        row_id="measurement",
        profile=profile,
        fields={
            "measurement_concept_id": 123,
            "value_as_number": 4.2,
            "unit_concept_id": 9448,
            "operator_concept_id": 4171755,
        },
    )

    assert row.fields["value_as_number"] == 4.2


def test_projected_output_row_rejects_unknown_slots() -> None:
    engine = OmopSemanticEngine.from_yaml_paths(
        registry_paths=[INSTANCE_DIR / "demographic.yaml"],
        profile_paths=[],
    )

    profile = engine.projection_profiles.get("measurement_numeric_with_unit")
    with pytest.raises(ValueError, match="not allowed by profile"):
        ProjectedOutputRow(
            row_id="measurement",
            profile=profile,
            fields={
                "measurement_concept_id": 123,
                "value_as_number": 4.2,
                "bogus_field": 99,
            },
        )
