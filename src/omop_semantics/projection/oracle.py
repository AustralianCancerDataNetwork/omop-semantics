"""The vocabulary questions projection asks, and a check that an answerer follows them.

omop-semantics holds no vocabulary, so projection asks a caller-supplied
``VocabularyOracle``. Each method below states what a correct answer is. The
rules follow the OMOP vocabulary tables, and ``is_descendant`` follows the
concept-set contract (``concept_ancestor``, with the self row). Implementations
run ``check_vocabulary_oracle`` in their own tests to show they follow them.
"""

from collections.abc import Iterable
from typing import TYPE_CHECKING, Protocol

from .result import CheckStatus, ClosedAnswerList

if TYPE_CHECKING:
    from . import ShapeRuntime

__all__ = ["VocabularyOracle", "check_vocabulary_oracle"]

# Sentinels that can never name a vocabulary row (concept IDs are positive), used
# to check the answers for unknown concepts and domains. Not vocabulary content.
_UNKNOWN_CONCEPT_ID = -1
_UNKNOWN_DOMAIN = "omop-semantics: no such domain"


class VocabularyOracle(Protocol):
    """Vocabulary facts for projection checks.

    Every method answers from the OMOP vocabulary tables. A method raises when
    the vocabulary cannot be read, except ``closed_answer_concept_ids``, which
    returns ``CheckStatus.deferred`` instead. A concept ID that is not in the
    ``concept`` table is unknown: the answers for it are ``False`` or ``None``,
    never an error.
    """

    def is_descendant(self, concept_id: int, ancestor_id: int) -> bool:
        """Is there a ``concept_ancestor`` row with this ancestor and descendant?

        True when ``concept_ancestor`` holds ``ancestor_concept_id = ancestor_id``
        and ``descendant_concept_id = concept_id`` at any level of separation.
        That includes ``concept_id == ancestor_id`` for standard and
        classification concepts, which have a level-0 row to themselves; do not
        filter those rows out. This is the descendant relation of the
        concept-set contract (``docs/valuesets.md``).
        """
        ...

    def is_standard(self, concept_id: int) -> bool:
        """Is the concept standard and valid?

        True when ``standard_concept = 'S'`` and ``invalid_reason`` is empty.
        Classification concepts (``'C'``), non-standard, invalid and unknown
        concepts are all ``False``.
        """
        ...

    def domain_of(self, concept_id: int) -> str | None:
        """The concept's ``domain_id``, or None for an unknown or invalid concept."""
        ...

    def reverse_relationship_concept_id(self, concept_id: int) -> int | None:
        """The concept ID of the reverse of a relationship concept.

        Looks up the ``relationship`` row whose ``relationship_concept_id`` is
        ``concept_id`` and returns the ``relationship_concept_id`` of the row its
        ``reverse_relationship_id`` names. None when ``concept_id`` is not a
        relationship concept.
        """
        ...

    def domain_concept_id(self, domain_id: str) -> int | None:
        """The ``domain_concept_id`` of a ``domain`` row, or None if there is none."""
        ...

    def closed_answer_concept_ids(self, question_concept_id: int) -> ClosedAnswerList:
        """The closed answer list of a question concept.

        The targets of valid ``Has Answer`` rows in ``concept_relationship``
        from this concept, as a non-empty frozenset. None when the concept has
        no such rows, including unknown concepts: never an empty set.
        ``CheckStatus.deferred`` when the vocabulary could not be read, so the
        check is reported as not done rather than failed.
        """
        ...


def _registry_concepts() -> tuple[set[int], list[tuple[int, int]]]:
    """Shipped concept IDs, and (member, anchor) pairs that may be descendants."""
    from omop_semantics.runtime.default_valuesets import runtime

    concepts: set[int] = set()
    candidate_pairs: list[tuple[int, int]] = []
    for value_set in runtime:
        for unit in runtime[value_set].members.values():
            exact = set(unit.exact_ids)
            anchors: set[int] = set()
            for group in unit.groups.values():
                anchors |= group.parent_ids | group.excluded_parent_ids
            concepts |= exact | anchors
            candidate_pairs.extend(
                (member, anchor) for anchor in anchors for member in exact if member != anchor
            )
    return concepts, sorted(set(candidate_pairs))


def _shape_relationship_concepts(shapes: "ShapeRuntime") -> set[int]:
    """Relationship concepts of the fact_relationship links in loaded shapes."""
    from .compiler import CompiledFactRelationship

    return {
        link.relationship_concept_id
        for shape in shapes._compiled.values()
        for link in shape.links
        if isinstance(link, CompiledFactRelationship)
    }


def check_vocabulary_oracle(
    oracle: VocabularyOracle,
    *,
    shapes: "ShapeRuntime | None" = None,
    concept_ids: Iterable[int] | None = None,
    descendant_pairs: Iterable[tuple[int, int]] = (),
    relationship_concept_ids: Iterable[int] = (),
) -> tuple[str, ...]:
    """Return every way ``oracle`` breaks the ``VocabularyOracle`` rules.

    An empty tuple means no rule was broken. The checks are about how the
    oracle answers, not what the vocabulary contains, so a concept missing from
    the vocabulary is not a failure:

    - an unknown concept and an unknown domain get ``False`` / ``None``;
    - a standard concept has a domain, and is its own descendant;
    - a concept's domain has a domain concept;
    - a closed answer list is never an empty set;
    - ``is_descendant`` is not symmetric: if a member is below an anchor, the
      anchor is not below the member;
    - a relationship's reverse reverses back to it.

    The concept IDs come from omop-semantics content, never from this
    function. By default they are the shipped registry's anchors and exact
    members, and candidate descendant pairs are each unit's members against its
    anchors, so the check runs against any full OMOP vocabulary. A vocabulary
    that holds only some concepts (a snapshot) passes ``concept_ids`` instead.
    Relationship concepts come from the shape catalogue: pass the
    ``ShapeRuntime`` the oracle will serve as ``shapes``, and the relationship
    concept of each of its ``fact_relationship`` links is checked. The shipped
    default shapes have none, so without ``shapes`` or explicit
    ``relationship_concept_ids`` the reverse check does not run.
    ``descendant_pairs`` are ``(descendant, ancestor)`` pairs the caller knows
    to be in ``concept_ancestor``; each must answer ``True``.
    """
    issues: list[str] = []
    descendant_pairs = list(descendant_pairs)
    if concept_ids is None:
        concepts, candidate_pairs = _registry_concepts()
    else:
        concepts, candidate_pairs = set(concept_ids), []

    unknown = _UNKNOWN_CONCEPT_ID
    if oracle.domain_of(unknown) is not None:
        issues.append(f"domain_of({unknown}) for an unknown concept is not None")
    if oracle.is_standard(unknown):
        issues.append(f"is_standard({unknown}) for an unknown concept is True")
    if oracle.is_descendant(unknown, unknown):
        issues.append(f"is_descendant({unknown}, {unknown}) for an unknown concept is True")
    if oracle.closed_answer_concept_ids(unknown) is not None:
        issues.append(f"closed_answer_concept_ids({unknown}) for an unknown concept is not None")
    if oracle.reverse_relationship_concept_id(unknown) is not None:
        issues.append(f"reverse_relationship_concept_id({unknown}) for an unknown concept is not None")
    if oracle.domain_concept_id(_UNKNOWN_DOMAIN) is not None:
        issues.append(f"domain_concept_id({_UNKNOWN_DOMAIN!r}) for an unknown domain is not None")

    for concept_id in sorted(concepts):
        standard = oracle.is_standard(concept_id)
        domain = oracle.domain_of(concept_id)
        if standard and domain is None:
            issues.append(f"is_standard({concept_id}) is True but domain_of is None")
        if standard and not oracle.is_descendant(concept_id, concept_id):
            issues.append(
                f"is_descendant({concept_id}, {concept_id}) is False: a standard concept "
                "is its own descendant (the concept_ancestor self row)"
            )
        if domain is not None and oracle.domain_concept_id(domain) is None:
            issues.append(f"domain_concept_id({domain!r}) is None for the domain of {concept_id}")
        answers = oracle.closed_answer_concept_ids(concept_id)
        if isinstance(answers, frozenset) and not answers:
            issues.append(
                f"closed_answer_concept_ids({concept_id}) is an empty set: "
                "no closed list is None"
            )
        elif not (answers is None or answers is CheckStatus.deferred or isinstance(answers, frozenset)):
            issues.append(
                f"closed_answer_concept_ids({concept_id}) returned {type(answers).__name__}: "
                "expected a frozenset, None or CheckStatus.deferred"
            )

    for descendant, ancestor in descendant_pairs:
        if not oracle.is_descendant(descendant, ancestor):
            issues.append(f"is_descendant({descendant}, {ancestor}) is False for a known pair")
    for descendant, ancestor in [*descendant_pairs, *candidate_pairs]:
        if descendant != ancestor and oracle.is_descendant(descendant, ancestor):
            if oracle.is_descendant(ancestor, descendant):
                issues.append(
                    f"is_descendant answers True both ways for {descendant} and {ancestor}: "
                    "check the argument order (concept_id, ancestor_id)"
                )

    relationships = set(relationship_concept_ids)
    if shapes is not None:
        relationships |= _shape_relationship_concepts(shapes)
    for relationship in sorted(relationships):
        reverse = oracle.reverse_relationship_concept_id(relationship)
        if reverse is None:
            issues.append(f"reverse_relationship_concept_id({relationship}) is None")
        elif oracle.reverse_relationship_concept_id(reverse) != relationship:
            issues.append(
                f"reverse_relationship_concept_id({reverse}) does not return {relationship}, "
                f"although {reverse} is the reverse of {relationship}"
            )
    return tuple(dict.fromkeys(issues))
