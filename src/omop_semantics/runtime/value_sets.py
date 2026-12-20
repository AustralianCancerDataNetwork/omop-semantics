"""
Runtime accessors for OMOP semantic value sets.

This module provides a lightweight, interactive runtime layer over declarative
OMOP semantic registries defined using LinkML schemas and YAML instance files.
It exposes semantic enums, groups, and concepts as Python attribute-accessible
namespaces, with rich ``repr`` and ``_repr_html_`` renderings for notebook
exploration.

The runtime API is designed for:

- Interactive exploration of available semantic objects in Jupyter
- Readable rule logic (e.g. ``runtime.genomic.genomic_value_group.genomic_positive``)
- Debugging and documentation of registry content
- Safe programmatic access to OMOP concept identifiers

The core abstractions are:

- ``RuntimeEnum``: wraps an ``OmopEnum`` as a label-concept_id namespace
- ``RuntimeGroup``: wraps an ``OmopGroup`` as a label-concept_id namespace
- ``RuntimeSemanticUnit``: aggregates enums, groups, and concepts under one unit
- ``RuntimeValueSet``: groups semantic units into named value sets
- ``RuntimeValueSets``: top-level registry namespace

This layer intentionally avoids mutability and database concerns and is intended
as a pure read-only semantic access layer.
"""

from abc import ABC
from dataclasses import dataclass
from functools import cache
from collections.abc import Collection, Iterator
from typing import TYPE_CHECKING, Mapping, Protocol, TypeVar

from omop_semantics.schema.generated_models.omop_named_sets import (
    CDMSemanticUnits,
    CDMValueSet,
    CDMValueSets,
    OmopConcept,
    OmopEnum,
    OmopGroup,
    OmopSemanticObject,
)
from omop_semantics.schema.generated_models.omop_semantic_registry import (
    OmopGroup as RegistryOmopGroup,
)
from .renderers import Html, h, table, tr


@cache
def _reserved_names(cls: type) -> frozenset[str]:
    """Public attribute names of a runtime class: a label with one of these names is hidden."""
    return frozenset(name for name in dir(cls) if not name.startswith("_"))


def _labelled_ids(owner: str, role: str, concepts) -> dict[str, int]:
    """Map label -> concept_id, rejecting a label used twice in one role."""
    by_label: dict[str, int] = {}
    for concept in concepts or []:
        if not (concept and concept.label and concept.concept_id):
            continue
        if concept.label in by_label:
            raise ValueError(f"{owner} uses label '{concept.label}' twice in its {role}")
        by_label[concept.label] = concept.concept_id
    return by_label


def _reject_reserved_labels(owner: str, labels, cls: type) -> None:
    if clash := sorted(set(labels) & _reserved_names(cls)):
        raise ValueError(
            f"{owner} uses reserved label(s) {clash}: attribute access would return the "
            f"{cls.__name__} attribute of the same name instead. Rename the label(s)."
        )


def check_group_anchors(group: OmopGroup | RegistryOmopGroup) -> None:
    """Reject a group that lists the same concept or label as both included and excluded.

    Such a group has no consistent meaning: the concept-set contract would drop the
    concept, while a label lookup could return either anchor.
    """
    owner = f"Group '{group.name or '[group]'}'"
    included = _labelled_ids(owner, "parent concepts", group.parent_concepts)
    excluded = _labelled_ids(owner, "excluded parent concepts", group.excluded_parent_concepts)
    if both := sorted(included.keys() & excluded.keys()):
        raise ValueError(f"{owner} uses label(s) {both} for both an included and an excluded anchor")
    included_ids = {c.concept_id for c in group.parent_concepts or [] if c and c.concept_id}
    excluded_ids = {c.concept_id for c in group.excluded_parent_concepts or [] if c and c.concept_id}
    if both_ids := sorted(included_ids & excluded_ids):
        raise ValueError(f"{owner} lists concept(s) {both_ids} as both included and excluded anchors")


class _RuntimeLabelledConcepts(ABC):
    """
    Thin shared base for runtime objects that expose a label -> concept_id mapping.
    """

    _by_label: Mapping[str, int]
    _name: str

    kind_label: str = "Concepts"   # overridden in subclasses
    kind_tag: str = "RuntimeConcepts"

    @property
    def labels(self) -> list[str]:
        return sorted(self._by_label.keys())

    def __getattr__(self, label: str) -> int:
        if label.startswith("_"):
            raise AttributeError(label)
        try:
            return self._by_label[label]
        except KeyError:
            raise AttributeError(label) from None

    def __repr__(self) -> str:
        labels = ", ".join(self.labels)
        return f"{self.kind_tag}({self._name}: [{labels}])"

    def _repr_html_(self) -> str:
        rows = [tr([label, cid]) for label, cid in sorted(self._by_label.items())]
        return Html(
            f"<h4>{h(self.kind_label)}: {h(self._name)}</h4>"
            + table(rows, header=["Label", "Concept ID"])
        ).raw

_REMOVED_GROUP_ACCESSORS = {
    "ids": "parent_ids",
    "excluded_ids": "excluded_parent_ids",
    "mapper": "parent_mapper()",
    "excluded_mapper": "excluded_parent_mapper()",
}


class RuntimeGroup(_RuntimeLabelledConcepts):
    """
    Runtime wrapper around an ``OmopGroup``.

    Exposes descendant-expanding parent concepts and excluded parent concepts
    as an attribute-accessible namespace. Use the role-specific accessors when
    passing concepts to downstream vocabulary expansion. A group has no flat
    ``ids`` or ``mapper()``: parent and excluded parent anchors expand
    differently, so callers must pick the role.

    This allows interactive access such as:

        >>> runtime.staging.t_stage_concepts.t3
        1634376

    """

    kind_label = "Group"
    kind_tag = "RuntimeGroup"

    def __init__(self, group: OmopGroup):
        self._group = group
        self._name = group.name or '[group]'
        owner = f"Group '{self._name}'"
        check_group_anchors(group)
        self._included_by_label = _labelled_ids(owner, "parent concepts", group.parent_concepts)
        self._excluded_by_label = _labelled_ids(
            owner, "excluded parent concepts", group.excluded_parent_concepts
        )
        self._by_label = self._included_by_label | self._excluded_by_label
        _reject_reserved_labels(owner, self._by_label, type(self))

    @property
    def parent_ids(self) -> set[int]:
        return set(self._included_by_label.values())

    @property
    def excluded_parent_ids(self) -> set[int]:
        return set(self._excluded_by_label.values())

    def parent_mapper(self) -> dict[str, int]:
        return dict(self._included_by_label)

    def excluded_parent_mapper(self) -> dict[str, int]:
        return dict(self._excluded_by_label)

    def __getattr__(self, label: str) -> int:
        try:
            return super().__getattr__(label)
        except AttributeError:
            if replacement := _REMOVED_GROUP_ACCESSORS.get(label):
                raise AttributeError(
                    f"RuntimeGroup.{label} was removed in omop-semantics 1.0; "
                    f"use {replacement}."
                ) from None
            raise

    @property
    def is_singleton(self) -> bool:
        """True when the group has one parent anchor and no excluded anchors."""
        return len(self._included_by_label) == 1 and not self._excluded_by_label

    @property
    def value(self) -> int:
        """
        Return the sole parent anchor of a singleton group.

        The ID is the anchor only: the group still denotes the anchor and all
        its descendants. Groups with several parents, or with exclusions,
        raise, because one ID cannot express them.
        """
        # ValueError, not AttributeError: the latter would fall through to
        # __getattr__ and lose this message.
        if len(self._included_by_label) != 1:
            raise ValueError(
                f"Group '{self._group.name}' has {len(self._included_by_label)} "
                "parent anchors; use parent_ids"
            )
        if self._excluded_by_label:
            raise ValueError(
                f"Group '{self._group.name}' has excluded anchors; one ID would "
                "drop them. Use parent_ids and excluded_parent_ids"
            )
        return next(iter(self._included_by_label.values()))

    def __int__(self) -> int:
        """Allow int(group) for singleton groups (see ``value``)."""
        return self.value

    def _repr_html_(self) -> str:
        rows = [
            tr([label, cid, "Parent anchor"])
            for label, cid in sorted(self._included_by_label.items())
        ]
        rows.extend(
            tr([label, cid, "Excluded parent anchor"])
            for label, cid in sorted(self._excluded_by_label.items())
        )
        return Html(
            f"<h4>{h(self.kind_label)}: {h(self._name)}</h4>"
            + table(rows, header=["Label", "Concept ID", "Role"])
        ).raw

class RuntimeEnum(_RuntimeLabelledConcepts):

    """
    Runtime wrapper around an ``OmopEnum``.

    Exposes enum members as a label to concept_id mapping, accessible via
    attribute access:

        >>> runtime.genomic.genomic_value_group.genomic_positive
        9191

    Attributes
    ----------
    labels : list[str]
        Sorted list of enum labels.
    ids : set[int]
        Complete set of exact concept IDs in the enum.

    """

    kind_label = "Enum"
    kind_tag = "RuntimeEnum"

    @property
    def ids(self) -> set[int]:
        return set(self._by_label.values())

    def mapper(self) -> dict[str, int]:
        return dict(self._by_label)

    def __init__(self, enum: OmopEnum):
        self._enum = enum
        self._name = enum.name or '[enum]'
        owner = f"Enum '{self._name}'"
        self._by_label = _labelled_ids(owner, "members", enum.enum_members)
        _reject_reserved_labels(owner, self._by_label, type(self))
        

class RuntimeConcept:
    def __init__(self, concept: OmopConcept):
        self._concept = concept

    @property
    def value(self) -> int | None:
        return self._concept.concept_id

    @property
    def values(self) -> set[int]:
        return {self.value if self.value else 0}


class ConceptGroupAnchors(Protocol):
    """Role-aware concept anchors exposed by a semantic unit."""

    @property
    def parent_ids(self) -> Collection[int]: ...

    @property
    def excluded_parent_ids(self) -> Collection[int]: ...

    @property
    def exact_ids(self) -> Collection[int]: ...

class RuntimeSemanticUnit:

    """
    Runtime container for a single semantic unit.

    A semantic unit may contain any combination of:

    - Named enums (``RuntimeEnum``)
    - Named groups (``RuntimeGroup``)
    - Named concepts (raw ``OmopConcept``)

    This class exposes:

    - Direct access to named enums/groups/concepts via attributes
    - Direct access to enum/group labels as attributes (flattened lookup)
    - Rich textual and HTML representations for introspection

    Example
    -------
        >>> runtime.genomic.genomic_value_group.genomic_positive
        9191

        >>> runtime.staging.t_stage_concepts.t4
        1634654
    """

    def __init__(self, unit: CDMSemanticUnits):
        self._unit = unit
        self.enums = {
            enum.name: RuntimeEnum(enum)
            for enum in (unit.named_enumerators or [])
            if enum and enum.name
        }
        self.groups = {
            group.name: RuntimeGroup(group)
            for group in (unit.named_groups or [])
            if group and group.name
        }
        self.concepts = {
            concept.name: concept
            for concept in (unit.named_concepts or [])
            if concept and concept.name
        }
        self._validate_flattened_labels()

    def _validate_flattened_labels(self) -> None:
        """Reject labels whose flattened attribute lookup would be ambiguous or hidden."""
        owners: dict[str, str] = {}
        reserved = _reserved_names(type(self)) | {"ids"}
        for kind, names in (("enum", self.enums), ("group", self.groups), ("concept", self.concepts)):
            for name in names:
                if name in reserved:
                    raise ValueError(
                        f"Semantic unit '{self._unit.name}' has a {kind} named '{name}', "
                        "which is a reserved RuntimeSemanticUnit attribute"
                    )
                if previous := owners.get(name):
                    raise ValueError(
                        f"Semantic unit '{self._unit.name}' has both {previous} and "
                        f"{kind} '{name}'"
                    )
                owners[name] = f"{kind} '{name}'"

        for kind, items in (("enum", self.enums), ("group", self.groups)):
            for item_name, item in items.items():
                for label in item.labels:
                    owner = f"{kind} '{item_name}'"
                    if label in reserved:
                        raise ValueError(
                            f"Semantic unit '{self._unit.name}' exposes reserved label "
                            f"'{label}' from {owner}: attribute access would return the "
                            "RuntimeSemanticUnit attribute instead. Rename the label."
                        )
                    if previous := owners.get(label):
                        raise ValueError(
                            f"Semantic unit '{self._unit.name}' exposes label '{label}' "
                            f"from both {previous} and {owner}"
                        )
                    owners[label] = owner


    @property
    def labels(self) -> list[str]:
        """Every label reachable by flattened attribute lookup on this unit."""
        names: set[str] = set(self.concepts)
        for item in (*self.enums.values(), *self.groups.values()):
            names |= set(item._by_label)
        return sorted(names)

    def _single_group(self) -> RuntimeGroup | None:
        if len(self.groups) > 1:
            raise ValueError(
                f"Semantic unit '{self._unit.name}' has multiple groups; "
                "role-specific group composition requires at most one"
            )
        return next(iter(self.groups.values()), None)

    @property
    def parent_ids(self) -> set[int]:
        """Return descendant-expanding anchors from the unit's governed group."""
        group = self._single_group()
        return group.parent_ids if group else set()

    @property
    def excluded_parent_ids(self) -> set[int]:
        """Return excluded descendant-expanding anchors from the governed group."""
        group = self._single_group()
        return group.excluded_parent_ids if group else set()

    @property
    def exact_ids(self) -> set[int]:
        """Return exact members declared by enums and named concepts."""
        vals: set[int] = set()
        for enum in self.enums.values():
            vals |= enum.ids
        for concept in self.concepts.values():
            if concept.concept_id is not None:
                vals.add(concept.concept_id)
        return vals

    def parent_mapper(self) -> dict[str, int]:
        group = self._single_group()
        return group.parent_mapper() if group else {}

    def excluded_parent_mapper(self) -> dict[str, int]:
        group = self._single_group()
        return group.excluded_parent_mapper() if group else {}

    def exact_mapper(self) -> dict[str, int]:
        mapped: dict[str, int] = {}
        for enum in self.enums.values():
            mapped.update(enum.mapper())
        for name, concept in self.concepts.items():
            if concept.concept_id is not None:
                mapped[concept.label or name] = concept.concept_id
        return mapped

    # Hidden from type checkers so typed trees (default_valuesets.pyi) report
    # misspelt names instead of falling back to this dynamic lookup.
    if not TYPE_CHECKING:
        def __getattr__(self, name: str) -> RuntimeEnum | RuntimeGroup | OmopConcept | int:
            if name in self.enums:
                return self.enums[name]
            if name in self.groups:
                # Always the group, however many anchors it has: a bare int
                # would read as an exact concept and drop expansion and
                # exclusions. int(group) is available for singletons.
                return self.groups[name]
            if name in self.concepts:
                return self.concepts[name]

            # Flattened label lookup only: methods and properties of member
            # enums/groups are not part of the unit's surface.
            for labelled_item in (self.enums, self.groups):
                for value in labelled_item.values():
                    if name in value._by_label:
                        return value._by_label[name]

            if name == "ids":
                raise AttributeError(
                    "RuntimeSemanticUnit.ids was removed in omop-semantics 1.0; use "
                    "exact_ids, parent_ids or excluded_parent_ids."
                )
            raise AttributeError(name) from None

    def __repr__(self) -> str:
        parts = []
        if self.enums:
            parts.append(f"enums={list(self.enums.keys())}")
        if self.groups:
            parts.append(f"groups={list(self.groups.keys())}")
        if self.concepts:
            parts.append(f"concepts={list(self.concepts.keys())}")

        inner = ", ".join(parts) if parts else "empty"
        return f"RuntimeSemanticUnit({self._unit.name}: {inner})"

    def _repr_html_(self) -> str:
        rows = []
        for name in sorted(self.enums):
            labels = ", ".join(self.enums[name]._by_label)
            rows.append(tr(["Enum (exact)", name, labels]))
        for name, g in sorted(self.groups.items()):
            labels = list(g._included_by_label)
            labels.extend(f"not {label}" for label in g._excluded_by_label)
            if labels:
                rows.append(tr(["Group (descendants)", name, ", ".join(labels)]))
        for name in sorted(self.concepts):
            rows.append(tr(["Concept (exact)", name, ""]))

        notes = getattr(self._unit, "notes", None)
        return Html(
            f"<h3>Semantic Unit: {h(self._unit.name)}</h3>"
            + (f"<p>{h(notes)}</p>" if notes else "")
            + table(rows, header=["Type", "Name", "Members"])
        ).raw
    
    def __dir__(self):
        names = set(self.enums) | set(self.groups) | set(self.concepts)

        for enum in self.enums.values():
            names |= set(enum._by_label.keys())

        for group in self.groups.values():
            names |= set(group._by_label.keys())

        return sorted(set(super().__dir__()) | names)

@dataclass(frozen=True)
class RuntimeValueSet:

    """
    Runtime representation of a named value set.

    A value set groups multiple semantic units under a single namespace or 
    conceptual module - no added functionality just for ease of access and use

    (e.g. ``genomic``, ``staging``, ``modifiers``).

    Semantic units can be accessed via attribute lookup:

        >>> runtime.genomic.genomic_value_group
        RuntimeSemanticUnit(...)

    """

    name: str
    members: dict[str, RuntimeSemanticUnit]

    # Hidden from type checkers so typed trees (default_valuesets.pyi) report
    # misspelt names instead of falling back to this dynamic lookup.
    if not TYPE_CHECKING:
        def __getattr__(self, name: str) -> RuntimeSemanticUnit:
            try:
                return self.members[name]
            except KeyError:
                raise AttributeError(name)
        
    def __repr__(self) -> str:
        keys = ", ".join(sorted(self.members.keys()))
        return f"RuntimeValueSet({self.name}: [{keys}])"

    def _repr_html_(self) -> str:
        rows = [
            tr([name, 
                ", ".join(unit.enums.keys()),
                ", ".join(unit.groups.keys()),
                ", ".join(unit.concepts.keys())])
            for name, unit in sorted(self.members.items())
        ]

        return Html(
            f"<h2>ValueSet: {h(self.name)}</h2>"
            + table(rows, header=["Semantic Unit", "Enums", "Groups", "Concepts"])
        ).raw
    
    def __dir__(self):
        return sorted(set(super().__dir__()) | set(self.members.keys()))
    

class RuntimeValueSets:

    """
    Top-level runtime namespace for all compiled value sets.

    This is the primary entry point for interactive access to the semantic
    registry:

        >>> runtime.genomic
        >>> runtime.staging
        >>> runtime.nlp

    Each attribute corresponds to a named ``RuntimeValueSet``.

    """

    def __init__(self, valuesets: dict[str, RuntimeValueSet]):
        self._valuesets = valuesets

    def __getitem__(self, name: str) -> RuntimeValueSet:
        return self._valuesets[name]

    def __iter__(self) -> Iterator[str]:
        """Iterate value set names, sorted."""
        return iter(sorted(self._valuesets))

    # Hidden from type checkers so typed trees (default_valuesets.pyi) report
    # misspelt names instead of falling back to this dynamic lookup.
    if not TYPE_CHECKING:
        def __getattr__(self, name: str) -> RuntimeValueSet:
            if name.startswith('_'):
                raise AttributeError(name)
            try:
                return self._valuesets[name]
            except KeyError:
                raise AttributeError(name) from None

    def __repr__(self) -> str:
        keys = ", ".join(sorted(self._valuesets.keys()))
        return f"RuntimeValueSets([{keys}])"

    def _repr_html_(self) -> str:
        
        rows = [
            tr([name, ", ".join(sorted(vs.members.keys()))])
            for name, vs in sorted(self._valuesets.items())
        ]

        return Html(
            "<h1>OMOP Semantic Registry</h1>"
            + table(rows, header=["ValueSet", "Semantic Units"])
        ).raw
    
    def __dir__(self):
        return sorted(set(super().__dir__()) | set(self._valuesets.keys()))
    
  
def compile_valuesets(defs: CDMValueSets) -> RuntimeValueSets:

    """
    Compile declarative CDM value set definitions into runtime objects.

    Parameters
    ----------
    defs : CDMValueSets
        Parsed value set definitions after interpolation.

    Returns
    -------
    RuntimeValueSets
        Runtime-accessible registry of all value sets and semantic units.

    Notes
    -----
    This step materialises the interactive runtime namespace used in notebooks
    and rule logic. It is intentionally pure and read-only.
    """

    compiled: dict[str, RuntimeValueSet] = {}

    for vs in defs.valuesets:
        members = {
            (unit.name or "[unlabelled]"): RuntimeSemanticUnit(unit)
            for unit in vs.semantic_units
        }

        compiled[vs.valueset_name] = RuntimeValueSet(
            name=vs.valueset_name,
            members=members,
        )

    return RuntimeValueSets(compiled)


def index_semantic_units(units: CDMSemanticUnits) -> dict[str, OmopSemanticObject]:
    """
    Build a name → semantic object index from a ``CDMSemanticUnits`` container.

    Parameters
    ----------
    units : CDMSemanticUnits
        Declarative semantic unit registry.

    Returns
    -------
    dict[str, OmopSemanticObject]
        Mapping from semantic unit name to underlying OMOP semantic object
        (enum, group, or concept).

    This index is used during interpolation of value set definitions.
    """

    index: dict[str, OmopSemanticObject] = {}

    for e in units.named_enumerators or []:
        if e.name:
            index[e.name] = e

    for g in units.named_groups or []:
        if g.name:
            index[g.name] = g

    for c in units.named_concepts or []:
        if c.name:
            index[c.name] = c

    return index


_COMPOSITE_REFERENCE_FIELDS = frozenset(
    {"named_enumerators", "named_groups", "named_concepts"}
)
_ALLOWED_COMPOSITE_FIELDS = _COMPOSITE_REFERENCE_FIELDS.union(
    {"name", "notes"}
)
SemanticObjectT = TypeVar("SemanticObjectT", OmopEnum, OmopGroup, OmopConcept)


def _semantic_object(
    reference: str,
    semantic_index: dict[str, OmopSemanticObject],
) -> OmopSemanticObject:
    try:
        return semantic_index[reference]
    except KeyError:
        raise KeyError(
            f"Unknown semantic unit referenced in valuesets.yaml: {reference}"
        ) from None


def _unit_from_object(name: str, obj: OmopSemanticObject) -> CDMSemanticUnits:
    if isinstance(obj, OmopEnum):
        return CDMSemanticUnits(name=name, named_enumerators=[obj])
    if isinstance(obj, OmopGroup):
        return CDMSemanticUnits(name=name, named_groups=[obj])
    if isinstance(obj, OmopConcept):
        return CDMSemanticUnits(name=name, named_concepts=[obj])
    raise TypeError(f"Unsupported semantic unit type: {type(obj)}")


def _composite_unit(
    member: dict,
    semantic_index: dict[str, OmopSemanticObject],
) -> CDMSemanticUnits:
    unexpected = set(member) - _ALLOWED_COMPOSITE_FIELDS
    if unexpected:
        raise ValueError(
            "Unsupported composite semantic-unit fields: "
            f"{', '.join(sorted(unexpected))}"
        )

    name = member.get("name")
    if not isinstance(name, str) or not name:
        raise ValueError("Composite semantic units require a non-empty name")

    notes = member.get("notes")
    if notes is not None and not isinstance(notes, str):
        raise TypeError(f"Composite semantic unit '{name}' notes must be a string")

    def typed_references(
        field: str,
        expected_type: type[SemanticObjectT],
    ) -> list[SemanticObjectT]:
        references = member.get(field, [])
        if not isinstance(references, list) or not all(
            isinstance(reference, str) for reference in references
        ):
            raise TypeError(
                f"Composite semantic unit '{name}' field '{field}' "
                "must be a list of string references"
            )
        resolved: list[SemanticObjectT] = []
        for reference in references:
            obj = _semantic_object(reference, semantic_index)
            if not isinstance(obj, expected_type):
                raise TypeError(
                    f"Composite semantic unit '{name}' references '{reference}' "
                    f"under '{field}', but it is {type(obj).__name__}"
                )
            resolved.append(obj)
        return resolved

    named_enums = typed_references("named_enumerators", OmopEnum)
    named_groups = typed_references("named_groups", OmopGroup)
    named_concepts = typed_references("named_concepts", OmopConcept)

    if len(named_groups) > 1:
        raise ValueError(
            f"Composite semantic unit '{name}' may reference at most one group"
        )

    if not (named_enums or named_groups or named_concepts):
        raise ValueError(
            f"Composite semantic unit '{name}' must reference at least one object"
        )

    return CDMSemanticUnits(
        name=name,
        notes=notes,
        named_enumerators=named_enums,
        named_groups=named_groups,
        named_concepts=named_concepts,
    )


def interpolate_valuesets(
    raw: dict,
    semantic_index: dict[str, OmopSemanticObject],
) -> CDMValueSets:
    """
    Interpolate value set definitions by resolving simple or composite references.

    A string member keeps the compact one-object-per-unit form. A mapping can
    compose one named semantic unit from references in ``named_groups``,
    ``named_enumerators``, and ``named_concepts``. Composite units intentionally
    permit at most one group so parent exclusions retain one unambiguous scope.

    Parameters
    ----------
    raw : dict
        Raw parsed YAML dictionary from ``valuesets.yaml``.
    semantic_index : dict[str, OmopSemanticObject]
        Lookup table mapping semantic unit names to OMOP semantic objects.

    Returns
    -------
    CDMValueSets
        Fully resolved value set definitions suitable for compilation into
        runtime objects.

    Raises
    ------
    KeyError
        If a referenced semantic unit name does not exist.
    TypeError
        If an unsupported semantic object type is encountered.
    """
    valuesets = []

    for vs in raw["valuesets"]:
        resolved_members: list[CDMSemanticUnits] = []

        for member in vs["semantic_units"]:
            if isinstance(member, str):
                obj = _semantic_object(member, semantic_index)
                resolved_members.append(_unit_from_object(member, obj))
            elif isinstance(member, dict):
                resolved_members.append(_composite_unit(member, semantic_index))
            else:
                raise TypeError(
                    "semantic_units entries must be string references or mappings"
                )

        valuesets.append(
            CDMValueSet(
                valueset_name=vs["name"],
                semantic_units=resolved_members,
            )
        )

    return CDMValueSets(valuesets=valuesets)
