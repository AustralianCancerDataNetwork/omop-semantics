"""CDM concept checks shared by static validation and row emission."""

from collections.abc import Iterator, Mapping
from threading import Lock
from typing import Any

from omop_semantics.cdm_domains import CDM_COLUMN_DOMAINS

from .compiler import CompiledEventLink, CompiledMap, CompiledRow, CompiledShape
from .models import ConstraintKind
from .result import (
    CheckOrigin,
    CheckStatus,
    ClosedAnswerList,
    ConstraintCheck,
)
from .oracle import VocabularyOracle


class CachedVocabulary:
    """Share every oracle answer for a shape runtime, so each is asked once.

    Deferred closed answer lists are not cached, so a later call can retry.
    """

    def __init__(self, oracle: VocabularyOracle) -> None:
        self._oracle = oracle
        self._concepts: dict[int, tuple[str | None, bool]] = {}
        self._answer_lists: dict[int, frozenset[int] | None] = {}
        self._descendants: dict[tuple[int, int], bool] = {}
        self._reverse: dict[int, int | None] = {}
        self._domain_concepts: dict[str, int | None] = {}
        self._lock = Lock()

    def _facts(self, concept_id: int) -> tuple[str | None, bool]:
        with self._lock:
            if concept_id not in self._concepts:
                self._concepts[concept_id] = (
                    self._oracle.domain_of(concept_id),
                    self._oracle.is_standard(concept_id),
                )
            return self._concepts[concept_id]

    def domain_of(self, concept_id: int) -> str | None:
        return self._facts(concept_id)[0]

    def is_standard(self, concept_id: int) -> bool:
        return self._facts(concept_id)[1]

    def is_descendant(self, concept_id: int, ancestor_id: int) -> bool:
        key = (concept_id, ancestor_id)
        with self._lock:
            if key not in self._descendants:
                self._descendants[key] = self._oracle.is_descendant(concept_id, ancestor_id)
            return self._descendants[key]

    def reverse_relationship_concept_id(self, concept_id: int) -> int | None:
        with self._lock:
            if concept_id not in self._reverse:
                self._reverse[concept_id] = self._oracle.reverse_relationship_concept_id(
                    concept_id
                )
            return self._reverse[concept_id]

    def domain_concept_id(self, domain_id: str) -> int | None:
        with self._lock:
            if domain_id not in self._domain_concepts:
                self._domain_concepts[domain_id] = self._oracle.domain_concept_id(domain_id)
            return self._domain_concepts[domain_id]

    def closed_answer_concept_ids(self, question_concept_id: int) -> ClosedAnswerList:
        with self._lock:
            if question_concept_id in self._answer_lists:
                return self._answer_lists[question_concept_id]
            answers = self._oracle.closed_answer_concept_ids(question_concept_id)
            if not isinstance(answers, CheckStatus):
                self._answer_lists[question_concept_id] = answers
            return answers


def check_column_concept(
    row: str,
    slot: str,
    concept_id: int,
    domains: tuple[str, ...],
    oracle: VocabularyOracle | None,
) -> ConstraintCheck:
    if concept_id == 0:
        status = CheckStatus.passed
    elif oracle is None:
        status = CheckStatus.deferred
    elif oracle.domain_of(concept_id) in domains and oracle.is_standard(concept_id):
        status = CheckStatus.passed
    else:
        status = CheckStatus.failed
    return ConstraintCheck(
        row,
        slot,
        ConstraintKind.domain,
        concept_id,
        ", ".join(domains),
        status,
        CheckOrigin.cdm,
    )


def check_column_fields(
    row: str,
    fields: Mapping[str, Any],
    domains: Mapping[str, tuple[str, ...]],
    oracle: VocabularyOracle | None,
) -> tuple[ConstraintCheck, ...]:
    return tuple(
        check_column_concept(row, slot, fields[slot], expected, oracle)
        for slot, expected in domains.items()
        if slot in fields
    )


def _map_concepts(mapping: CompiledMap) -> Iterator[int | float]:
    yield from mapping.values.values()
    yield from (concept for _, concept in mapping.binding_codes)


def _row_candidates(compiled: CompiledRow) -> Iterator[tuple[str, int | float]]:
    profile = compiled.profile
    if compiled.concept_id is not None:
        yield profile.concept_slot, compiled.concept_id
    for constraint in compiled.constraints:
        yield from (
            (profile.concept_slot, concept) for concept in sorted(constraint.exact)
        )
    if profile.value_slot is not None and compiled.value_map is not None:
        yield from (
            (profile.value_slot, concept)
            for concept in _map_concepts(compiled.value_map)
        )
    for derivation, mapping in zip(
        compiled.row.derivations, compiled.derivation_maps, strict=True
    ):
        yield from (
            (derivation.target_slot, concept) for concept in _map_concepts(mapping)
        )
    if profile.unit_slot is not None and compiled.units is not None:
        units = compiled.units
        candidates = set(units.allowed or ()) | units.conversions.keys()
        if units.canonical is not None:
            candidates.add(units.canonical)
        yield from ((profile.unit_slot, concept) for concept in sorted(candidates))


def static_column_checks(
    shape: CompiledShape, oracle: VocabularyOracle
) -> Iterator[ConstraintCheck]:
    for row in shape.rows:
        for slot, concept in dict.fromkeys(_row_candidates(row)):
            domains = row.column_domains.get(slot)
            if domains and isinstance(concept, int):
                yield check_column_concept(row.row.id, slot, concept, domains, oracle)
    for link in shape.links:
        if isinstance(link, CompiledEventLink):
            yield from check_column_fields(
                link.link.source_row,
                {link.mechanism.field_concept_column: link.field_concept},
                CDM_COLUMN_DOMAINS.get(link.mechanism.linking_table, {}),
                oracle,
            )
