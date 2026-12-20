"""Collect every concept id the bundled instance files and runtime declare."""

from __future__ import annotations

from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from importlib.resources import files
from importlib.resources.abc import Traversable
from typing import Any

from ruamel.yaml import YAML

from omop_semantics.runtime.value_sets import RuntimeSemanticUnit, RuntimeValueSets

# Concepts under these keys are hierarchy anchors: their descendants are
# included (or excluded), so the anchor itself is used for expansion.
ANCHOR_KEYS = frozenset({"parent_concepts", "excluded_parent_concepts"})


@dataclass(frozen=True)
class ConceptRef:
    """One ``concept_id`` written in an instance file."""

    concept_id: int
    file: str
    line: int | None
    owner: str
    label: str | None
    anchor: bool

    @property
    def location(self) -> str:
        return f"{self.file}:{self.line}" if self.line else self.file


def _instance_files() -> list[Traversable]:
    root = files("omop_semantics").joinpath("schema", "instances")
    return sorted(
        (entry for entry in root.iterdir() if entry.name.endswith(".yaml")),
        key=lambda entry: entry.name,
    )


def _line_of(node: Any, key: str) -> int | None:
    lc = getattr(node, "lc", None)
    if lc is None:
        return None
    try:
        return lc.key(key)[0] + 1
    except (KeyError, TypeError):
        return None


def _walk(
    node: Any, *, file: str, owner: str, anchor: bool
) -> Iterator[ConceptRef]:
    if isinstance(node, Mapping):
        concept_id = node.get("concept_id")
        if isinstance(concept_id, int) and not isinstance(concept_id, bool):
            label = node.get("label")
            yield ConceptRef(
                concept_id=int(concept_id),
                file=file,
                line=_line_of(node, "concept_id"),
                owner=owner,
                label=str(label) if label is not None else None,
                anchor=anchor,
            )
        for key, value in node.items():
            if key != "concept_id":
                yield from _walk(
                    value, file=file, owner=owner, anchor=anchor or key in ANCHOR_KEYS
                )
    elif isinstance(node, list):
        for item in node:
            yield from _walk(item, file=file, owner=owner, anchor=anchor)


def _owner(top_key: str, item: Any) -> str:
    if isinstance(item, Mapping):
        for key in ("name", "label"):
            value = item.get(key)
            if value is not None:
                return str(value)
    return top_key


def collect_concept_refs() -> list[ConceptRef]:
    """Return every ``concept_id`` in the bundled instance files, in file order.

    Each reference is owned by its top-level entry: the ``name`` (or ``label``)
    of a list item under a top-level key, otherwise the top-level key itself.
    """
    yaml = YAML()  # round-trip, so each concept_id keeps its line number
    refs: list[ConceptRef] = []
    for entry in _instance_files():
        data = yaml.load(entry.read_text())
        if not isinstance(data, Mapping):
            continue
        for top_key, value in data.items():
            items = value if isinstance(value, list) else [value]
            for item in items:
                refs.extend(
                    _walk(
                        item,
                        file=entry.name,
                        owner=_owner(str(top_key), item),
                        anchor=str(top_key) in ANCHOR_KEYS,
                    )
                )
    return refs


def unit_concept_ids(unit: RuntimeSemanticUnit) -> frozenset[int]:
    """Every id a semantic unit declares: anchors, exclusions and exact members."""
    ids = set(unit.exact_ids)
    for group in unit.groups.values():
        ids |= group.parent_ids | group.excluded_parent_ids
    return frozenset(ids)


def runtime_concept_ids(
    registry: RuntimeValueSets,
) -> dict[str, dict[str, frozenset[int]]]:
    """Map each runtime value set to its semantic units' concept ids."""
    return {
        name: {
            unit_name: unit_concept_ids(unit)
            for unit_name, unit in sorted(registry[name].members.items())
        }
        for name in registry
    }


__all__ = [
    "ANCHOR_KEYS",
    "ConceptRef",
    "collect_concept_refs",
    "runtime_concept_ids",
    "unit_concept_ids",
]
