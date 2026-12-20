from __future__ import annotations

import warnings

import pytest

from omop_semantics.runtime.default_valuesets import enumerators, runtime
from omop_semantics.runtime.mosaiq import RT_DOSE_FIELD_SUM_MAPPING_CONTEXT
from omop_semantics.runtime.value_sets import (
    compile_valuesets,
    index_semantic_units,
    interpolate_valuesets,
)


def test_default_valuesets_support_stable_attribute_access() -> None:
    assert runtime.types.disease_episode_types.episode_of_care == 32533
    assert runtime.types.source_types.ehr == 32817
    condition_status = runtime.condition_modifiers.condition_status
    assert condition_status.primary_diagnosis == 32902
    assert condition_status.secondary_diagnosis == 32908


@pytest.mark.parametrize(
    ("label", "concept_id"),
    [
        ("ehr", 32817),
        ("standard_algorithm", 32880),
        ("standard_algorithm_from_ehr", 32882),
    ],
)
def test_source_types_use_standard_type_concepts(label: str, concept_id: int) -> None:
    assert runtime.types.source_types.exact_mapper()[label] == concept_id


def test_source_types_drop_non_standard_ids() -> None:
    labels = runtime.types.source_types.exact_mapper()
    for legacy in ("derived_value", "ehr_defined", "ehr_derived", "rt_care_plan"):
        assert legacy not in labels


def test_disease_extent_uses_the_standard_episode_concepts() -> None:
    episode_types = runtime.types.disease_episode_types
    assert (episode_types.confined, episode_types.invasive, episode_types.metastatic) == (
        32942,
        32943,
        32944,
    )


def test_telehealth_uses_the_standard_visit_id() -> None:
    visits = runtime.visits.visit_modalities
    assert visits.exact_mapper() == {
        "outpatient": 9202,
        "inpatient": 9201,
        "telehealth": 722455,
        "home_visit": 581476,
    }


@pytest.mark.parametrize(
    ("label", "concept_id"),
    [
        ("radonc", 38004509),
        ("medonc", 38004507),
        ("pall_care", 38004462),
        ("dietitian", 38003690),
        ("occupational_therapist", 38004492),
        ("speech_therapist", 38004460),
        ("haematologist", 38004501),
        ("gynaecologist", 38003902),
        ("radiation_therapist", 38004181),
        ("geneticist", 32412),
        ("medical_doctor", 32577),
    ],
)
def test_encounter_specialties_use_standard_provider_concepts(
    label: str, concept_id: int
) -> None:
    assert (
        runtime.cancer_procedures.encounter_provider_specialty.exact_mapper()[label]
        == concept_id
    )


def test_observations_expose_family_history_and_yes_no_concepts() -> None:
    assert (
        runtime.observations.family_history_observation.family_history_of_clinical_finding
        == 4167217
    )
    assert runtime.observations.yes_no_answers.yes == 4188539
    assert runtime.observations.yes_no_answers.no == 4188540


def test_runtime_attribute_lookup_respects_namespace_boundaries() -> None:
    assert runtime.staging.t_stage_concepts.t3 == 1634376

    assert not hasattr(runtime.staging, "t3")
    assert not hasattr(runtime.staging.t_stage_concepts, "not_a_concept")
    assert not hasattr(runtime, "not_a_value_set")

    with pytest.raises(AttributeError):
        runtime.staging.t3
    with pytest.raises(AttributeError):
        runtime.staging.t_stage_concepts.not_a_concept


def test_default_valuesets_expose_id_sets_for_downstream_use() -> None:
    episode_types = runtime.types.disease_episode_types

    assert 32533 in episode_types.ids
    assert 32949 in episode_types.ids
    assert "episode_of_care" in episode_types.labels


def test_metastatic_disease_has_a_narrow_descendant_expanding_unit() -> None:
    metastatic = runtime.condition_modifiers.metastatic_disease_concepts
    broad = runtime.condition_modifiers.condition_modifier_values

    assert metastatic.parent_ids == {broad.metastatic_disease}
    assert metastatic.excluded_parent_ids == set()
    assert metastatic.exact_ids == set()


def test_cancer_procedure_groups_expose_governed_modality_anchors() -> None:
    procedure_types = runtime.cancer_procedures.cancer_procedure_types
    radiotherapy = runtime.cancer_procedures.radiotherapy
    surgery = runtime.cancer_procedures.cancer_indicating_surgery
    diagnostic = runtime.cancer_procedures.diagnostic_staging_procedure

    assert procedure_types.surgical_procedure == 4301351
    assert procedure_types.rt_procedure == 1242725
    assert procedure_types.rt_externalbeam == 4141448
    assert procedure_types.rt_brachytherapy == 40317890
    assert radiotherapy.parent_ids == {1242725, 4141448, 40317890}

    assert surgery.parent_mapper() == {
        "lung_excision": 4000882,
        "gi_tract_excision": 4041977,
        "large_intestine_excision": 4029565,
        "kidney_excision": 4027426,
        "urinary_bladder_excision": 4029571,
        "prostate_operation": 4250917,
        "breast_operation": 4194253,
        "liver_operation": 4171687,
        "endocrine_system_excision": 4027422,
        "lymph_node_excision": 4238646,
    }
    assert surgery.exact_mapper() == {"lobectomy": 4054047}
    assert surgery.exact_ids == {4054047}
    assert surgery.lobectomy == 4054047
    assert diagnostic.parent_ids == {4228202}
    assert diagnostic.exact_ids == {4120443}
    assert diagnostic.excisional_biopsy == 4228202
    assert diagnostic.bone_marrow_sampling == 4120443

    surgery_parents = (
        runtime.cancer_procedures.cancer_indicating_surgery_parent_concepts
    )
    assert surgery_parents.parent_ids == surgery.parent_ids

    diagnostic_parents = (
        runtime.cancer_procedures.diagnostic_staging_procedure_parent_concepts
    )
    assert diagnostic_parents.parent_ids == diagnostic.parent_ids

    with pytest.raises(AttributeError):
        runtime.cancer_procedures.cancer_indicating_surgery_point_concepts
    with pytest.raises(AttributeError):
        runtime.cancer_procedures.diagnostic_staging_procedure_point_concepts

    surgery_html = surgery._repr_html_()
    assert "Group (descendants)" in surgery_html
    assert "Enum (exact)" in surgery_html
    assert "lung_excision" in surgery_html
    assert "lobectomy" in surgery_html
    assert "Cancer-directed surgery" in surgery_html


def test_group_ids_are_deprecated_but_enum_ids_remain_supported() -> None:
    surgery = runtime.cancer_procedures.cancer_indicating_surgery
    surgery_group = surgery.groups["cancer_indicating_surgery_parent_concepts"]

    with pytest.warns(DeprecationWarning, match="use parent_ids"):
        assert surgery_group.ids == surgery.parent_ids

    with pytest.warns(DeprecationWarning, match="group-backed units"):
        assert surgery.ids == surgery.parent_ids | surgery.exact_ids

    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        assert 32533 in runtime.types.disease_episode_types.ids
    assert not [warning for warning in caught if warning.category is DeprecationWarning]


def test_composite_semantic_units_reject_ambiguous_group_composition() -> None:
    semantic_index = index_semantic_units(enumerators)
    raw = {
        "valuesets": [
            {
                "name": "invalid",
                "semantic_units": [
                    {
                        "name": "too_many_groups",
                        "named_groups": ["t_stage_concepts", "n_stage_concepts"],
                    }
                ],
            }
        ]
    }

    with pytest.raises(ValueError, match="at most one group"):
        interpolate_valuesets(raw, semantic_index)


def test_composite_semantic_units_validate_typed_references() -> None:
    semantic_index = index_semantic_units(enumerators)
    raw = {
        "valuesets": [
            {
                "name": "invalid",
                "semantic_units": [
                    {
                        "name": "wrong_type",
                        "named_enumerators": ["t_stage_concepts"],
                    }
                ],
            }
        ]
    }

    with pytest.raises(TypeError, match="under 'named_enumerators'"):
        interpolate_valuesets(raw, semantic_index)


def test_composite_semantic_units_reject_flattened_label_collisions() -> None:
    semantic_index = index_semantic_units(enumerators)
    raw = {
        "valuesets": [
            {
                "name": "invalid",
                "semantic_units": [
                    {
                        "name": "duplicate_labels",
                        "named_enumerators": [
                            "cancer_consult_types",
                            "encounter_provider_specialty",
                        ],
                    }
                ],
            }
        ]
    }

    definitions = interpolate_valuesets(raw, semantic_index)
    with pytest.raises(ValueError, match="exposes label 'medonc'"):
        compile_valuesets(definitions)


def test_sact_drug_classification_exposes_inclusion_and_exclusion_anchors() -> None:
    sact = runtime.sact.sact_drug_classification

    assert sact.atc_antineoplastic_and_immunomodulating == 21601386
    assert sact.hemonc_supportive_medication == 35807271
    assert sact.parent_ids == {21601386}
    assert sact.excluded_parent_ids == {35807271}
    assert sact.excluded_parent_mapper() == {"hemonc_supportive_medication": 35807271}


def test_radiotherapy_dose_uses_exact_observable_and_absorbed_dose_concepts() -> None:
    assert RT_DOSE_FIELD_SUM_MAPPING_CONTEXT == "rt_dose_field_sum"
    assert runtime.modifiers.modifier_fields.procedure_occurrence_id == 1147082
    modifier = runtime.treatment_modifiers.numeric_procedure_modifiers
    units = runtime.measurements_numeric.radiation_dose_units

    assert modifier.actual_external_beam_dose == 4160593
    assert modifier.exact_ids == {4160593}
    assert units.exact_mapper() == {"gy": 9519, "cgy": 32666}
