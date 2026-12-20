"""Value-set YAML that would be ambiguous at runtime is rejected when it loads."""

from __future__ import annotations

import pytest

from omop_semantics.runtime import RuntimeEnum, RuntimeGroup
from omop_semantics.runtime.resolver import OmopSemanticResolver
from omop_semantics.runtime.value_sets import RuntimeSemanticUnit
from omop_semantics.schema.generated_models.omop_named_sets import (
    CDMSemanticUnits,
    Concept,
    OmopEnum,
    OmopGroup,
)
from omop_semantics.schema.generated_models.omop_semantic_registry import (
    OmopGroup as RegistryOmopGroup,
)
from omop_semantics.schema.generated_models.omop_semantic_registry import (
    Concept as RegistryConcept,
)


def _group(parents, excluded=()):
    return OmopGroup(
        class_uri="OmopGroup",
        name="g",
        parent_concepts=[Concept(concept_id=i, label=lab) for i, lab in parents],
        excluded_parent_concepts=[Concept(concept_id=i, label=lab) for i, lab in excluded],
    )


def _enum(members, name="e"):
    return OmopEnum(
        class_uri="OmopEnum",
        name=name,
        enum_members=[Concept(concept_id=i, label=lab) for i, lab in members],
    )


@pytest.mark.parametrize("label", ["labels", "value", "parent_ids", "is_singleton"])
def test_group_rejects_labels_hidden_by_its_attributes(label: str) -> None:
    with pytest.raises(ValueError, match="reserved label"):
        RuntimeGroup(_group([(1, label)]))


@pytest.mark.parametrize("label", ["labels", "ids", "mapper"])
def test_enum_rejects_labels_hidden_by_its_attributes(label: str) -> None:
    with pytest.raises(ValueError, match="reserved label"):
        RuntimeEnum(_enum([(1, label)]))


def test_group_rejects_one_label_for_included_and_excluded_anchors() -> None:
    with pytest.raises(ValueError, match="both an included and an excluded anchor"):
        RuntimeGroup(_group([(1, "x")], excluded=[(2, "x")]))


def test_group_rejects_one_concept_as_included_and_excluded() -> None:
    with pytest.raises(ValueError, match=r"concept\(s\) \[1\] as both included and excluded"):
        RuntimeGroup(_group([(1, "keep")], excluded=[(1, "drop")]))


def test_labels_must_be_unique_within_a_role() -> None:
    with pytest.raises(ValueError, match="uses label 'x' twice"):
        RuntimeEnum(_enum([(1, "x"), (2, "x")]))
    with pytest.raises(ValueError, match="uses label 'x' twice"):
        RuntimeGroup(_group([(1, "x"), (2, "x")]))


def test_unit_rejects_flattened_labels_hidden_by_unit_attributes() -> None:
    unit = CDMSemanticUnits(name="u", named_enumerators=[_enum([(1, "exact_ids")])])
    # The enum allows it (not an enum attribute), the flattened unit lookup does not.
    with pytest.raises(ValueError, match="reserved label 'exact_ids'"):
        RuntimeSemanticUnit(unit)


def test_unit_rejects_a_label_that_shadows_a_member_name() -> None:
    unit = CDMSemanticUnits(
        name="u",
        named_enumerators=[_enum([(1, "a")], name="first"), _enum([(2, "first")], name="second")],
    )
    with pytest.raises(ValueError, match="'first' from both enum 'first'"):
        RuntimeSemanticUnit(unit)


def test_template_resolver_rejects_a_concept_both_included_and_excluded() -> None:
    group = RegistryOmopGroup(
        class_uri="OmopGroup",
        name="g",
        parent_concepts=[RegistryConcept(concept_id=1)],
        excluded_parent_concepts=[RegistryConcept(concept_id=1)],
    )
    with pytest.raises(ValueError, match="both included and excluded"):
        OmopSemanticResolver().resolve(group)


def test_template_membership_is_anchor_membership() -> None:
    # Anchors resolve to themselves only: no descendant expansion without a vocabulary.
    group = RegistryOmopGroup(
        class_uri="OmopGroup",
        name="g",
        parent_concepts=[RegistryConcept(concept_id=1)],
        excluded_parent_concepts=[RegistryConcept(concept_id=2)],
    )
    assert OmopSemanticResolver().resolve(group) == {1}
