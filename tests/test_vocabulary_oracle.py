"""The VocabularyOracle rules, and check_vocabulary_oracle catching each way to break them."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path

import pytest

import omop_semantics.projection.result as result_module
from shape_fixtures import write_shapes
from omop_semantics.projection import (
    CheckStatus,
    ShapeRuntime,
    VocabularyOracle,
    check_vocabulary_oracle,
)

PARENT, CHILD, CLASSIFIER, NON_STANDARD, INVALID, QUESTION, YES, NO = (
    10, 11, 12, 13, 14, 20, 21, 22,
)
DUE_TO_OF, HAS_DUE_TO = 44818878, 44818780
CONCEPTS = (PARENT, CHILD, CLASSIFIER, NON_STANDARD, INVALID, QUESTION, YES, NO)


@dataclass
class TableOracle:
    """Answers from in-memory vocabulary tables, following every rule."""

    concept: dict[int, tuple[str, str | None, str | None]] = field(
        default_factory=lambda: {
            # concept_id: (domain_id, standard_concept, invalid_reason)
            PARENT: ("Condition", "S", None),
            CHILD: ("Condition", "S", None),
            CLASSIFIER: ("Drug", "C", None),
            NON_STANDARD: ("Condition", None, None),
            INVALID: ("Condition", None, "D"),
            QUESTION: ("Observation", "S", None),
            YES: ("Meas Value", "S", None),
            NO: ("Meas Value", "S", None),
        }
    )
    # (ancestor, descendant), self rows for standard and classification concepts included.
    ancestor: set[tuple[int, int]] = field(
        default_factory=lambda: {
            (PARENT, PARENT), (CHILD, CHILD), (PARENT, CHILD), (CLASSIFIER, CLASSIFIER),
            (QUESTION, QUESTION), (YES, YES), (NO, NO),
        }
    )
    has_answer: dict[int, frozenset[int]] = field(
        default_factory=lambda: {QUESTION: frozenset({YES, NO})}
    )
    relationship: dict[int, int] = field(
        default_factory=lambda: {DUE_TO_OF: HAS_DUE_TO, HAS_DUE_TO: DUE_TO_OF}
    )
    domain: dict[str, int] = field(
        default_factory=lambda: {"Condition": 19, "Drug": 13, "Observation": 27, "Meas Value": 34}
    )

    def is_descendant(self, concept_id: int, ancestor_id: int) -> bool:
        return (ancestor_id, concept_id) in self.ancestor

    def is_standard(self, concept_id: int) -> bool:
        row = self.concept.get(concept_id)
        return row is not None and row[1] == "S" and not row[2]

    def domain_of(self, concept_id: int) -> str | None:
        row = self.concept.get(concept_id)
        return row[0] if row is not None and not row[2] else None

    def reverse_relationship_concept_id(self, concept_id: int) -> int | None:
        return self.relationship.get(concept_id)

    def domain_concept_id(self, domain_id: str) -> int | None:
        return self.domain.get(domain_id)

    def closed_answer_concept_ids(self, question_concept_id: int):
        return self.has_answer.get(question_concept_id)


def check(oracle: VocabularyOracle, **kwargs) -> tuple[str, ...]:
    kwargs.setdefault("concept_ids", CONCEPTS)
    return check_vocabulary_oracle(oracle, **kwargs)


def test_an_oracle_that_follows_the_rules_passes(site_shapes: ShapeRuntime) -> None:
    assert check(TableOracle(), descendant_pairs=[(CHILD, PARENT)], shapes=site_shapes) == ()


def test_the_registry_default_passes_on_a_vocabulary_missing_its_concepts() -> None:
    # Missing concepts are vocabulary content, not oracle behaviour.
    assert check_vocabulary_oracle(TableOracle()) == ()


def test_dropping_self_rows_is_caught() -> None:
    oracle = TableOracle()
    oracle.ancestor = {pair for pair in oracle.ancestor if pair[0] != pair[1]}
    issues = check(oracle)
    assert any(f"is_descendant({PARENT}, {PARENT}) is False" in issue for issue in issues)


def test_swapped_is_descendant_arguments_are_caught() -> None:
    oracle = TableOracle()
    oracle.ancestor |= {(CHILD, PARENT)}  # now answers True both ways
    issues = check(oracle, descendant_pairs=[(CHILD, PARENT)])
    assert any("both ways" in issue for issue in issues)


def test_a_known_pair_answering_false_is_caught() -> None:
    issues = check(TableOracle(), descendant_pairs=[(PARENT, CHILD)])
    assert any(f"is_descendant({PARENT}, {CHILD}) is False for a known pair" in i for i in issues)


def test_an_empty_answer_list_is_caught() -> None:
    oracle = TableOracle()
    oracle.has_answer[PARENT] = frozenset()
    assert any("empty set" in issue for issue in check(oracle))


def test_deferred_answer_lists_are_allowed() -> None:
    class Unreachable(TableOracle):
        def closed_answer_concept_ids(self, question_concept_id: int):
            if question_concept_id == QUESTION:
                return CheckStatus.deferred
            return super().closed_answer_concept_ids(question_concept_id)

    assert check(Unreachable()) == ()


def test_answers_for_unknown_and_invalid_concepts_are_checked() -> None:
    class Loose(TableOracle):
        def domain_of(self, concept_id: int) -> str | None:
            return "Condition"  # even for unknown concepts

        def is_standard(self, concept_id: int) -> bool:
            return concept_id in self.concept  # ignores standard_concept and validity

    issues = check(Loose())
    assert any("domain_of(-1) for an unknown concept is not None" in i for i in issues)
    assert any(f"is_descendant({NON_STANDARD}, {NON_STANDARD}) is False" in i for i in issues)


DUE_TO_SHAPE = {
    "name": "condition_due_to",
    "version": "1",
    "rows": [
        {
            "id": "cause",
            "profile": "condition_simple",
            "concept": {"role": "concept"},
            "value": {"kind": "presence"},
        }
    ],
    "roles": ["concept", "syndrome"],
    "optional_roles": ["syndrome"],
    "links": [
        {
            "source_row": "cause",
            "mechanism": "fact_relationship",
            "relationship_concept_id": DUE_TO_OF,
            "target_item": {"role": "syndrome"},
            "target_table": "condition_occurrence",
        }
    ],
}


@pytest.fixture
def site_shapes(tmp_path: Path) -> ShapeRuntime:
    return ShapeRuntime.from_yaml_paths([write_shapes(tmp_path, DUE_TO_SHAPE)])


def test_relationship_concepts_come_from_the_loaded_shapes(site_shapes: ShapeRuntime) -> None:
    from omop_semantics.projection.oracle import _shape_relationship_concepts

    assert _shape_relationship_concepts(site_shapes) == {DUE_TO_OF}
    assert _shape_relationship_concepts(ShapeRuntime.from_yaml_paths()) == set()


def test_a_one_way_reverse_relationship_is_caught(site_shapes: ShapeRuntime) -> None:
    oracle = TableOracle()
    oracle.relationship = {DUE_TO_OF: HAS_DUE_TO}
    issues = check(oracle, shapes=site_shapes)
    assert any(f"reverse_relationship_concept_id({HAS_DUE_TO}) does not return" in i for i in issues)
    # Without shapes or explicit IDs, no relationship concept is checked.
    assert check(oracle) == ()


def test_a_relationship_missing_from_the_vocabulary_is_caught(site_shapes: ShapeRuntime) -> None:
    oracle = TableOracle()
    oracle.relationship = {}
    issues = check(oracle, shapes=site_shapes)
    assert f"reverse_relationship_concept_id({DUE_TO_OF}) is None" in issues


def test_the_protocol_lives_in_its_own_module() -> None:
    from omop_semantics.projection import oracle

    assert oracle.VocabularyOracle is VocabularyOracle
    assert not hasattr(result_module, "VocabularyOracle")
    for method in (
        "is_descendant",
        "is_standard",
        "domain_of",
        "reverse_relationship_concept_id",
        "domain_concept_id",
        "closed_answer_concept_ids",
    ):
        assert getattr(VocabularyOracle, method).__doc__, method


@pytest.mark.parametrize("concept_id", [PARENT, CHILD, QUESTION])
def test_table_oracle_self_rows_hold_for_standard_concepts(concept_id: int) -> None:
    assert TableOracle().is_descendant(concept_id, concept_id)
