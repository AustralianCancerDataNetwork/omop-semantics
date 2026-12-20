#!/usr/bin/env python
"""Audit the concept IDs bundled with omop-semantics against a local OMOP vocabulary.

Run from an omop-semantics checkout::

    uv run --group audit scripts/audit_concepts.py [--database NAME]

The report says, per runtime value set and per instance file, whether every
bundled concept is present, valid and standard in your local vocabulary build.
It is read-only and exits 0 whenever a report is produced, whatever it finds;
it exits 2 only when the vocabulary cannot be reached.

Vocabulary access goes through omop-alchemy: its CDM models, its validity and
standard-concept predicates, its ``Maps to`` select, and its stack-config
resolution of the ``cdm_db`` database. This script is not part of the
omop-semantics package, so the package never depends on omop-alchemy (which
depends on omop-semantics through its ``semantics`` extra).
"""

from __future__ import annotations

import argparse
import sys
from collections import defaultdict
from collections.abc import Collection, Iterable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum
from importlib.resources import files
from importlib.resources.abc import Traversable
from typing import TYPE_CHECKING, Any, Protocol

from ruamel.yaml import YAML

from omop_semantics.runtime.value_sets import RuntimeSemanticUnit, RuntimeValueSets

if TYPE_CHECKING:
    import sqlalchemy as sa


# --- Concept references in the bundled instance files and runtime -----------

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


# --- Classification and report (no database) ---------------------------------

ENUMERATORS_FILE = "enumerators.yaml"


class Status(StrEnum):
    OK = "ok"
    CLASSIFICATION = "classification"
    NON_STANDARD = "non_standard"
    INVALID = "invalid"
    MISSING = "missing"


class Verdict(StrEnum):
    OK = "OK"
    CHECK = "CHECK"
    DRIFT = "DRIFT"
    MISSING = "MISSING"


_VERDICT_OF = {
    Status.OK: Verdict.OK,
    Status.CLASSIFICATION: Verdict.CHECK,
    Status.NON_STANDARD: Verdict.DRIFT,
    Status.INVALID: Verdict.DRIFT,
    Status.MISSING: Verdict.MISSING,
}
_SEVERITY = {Verdict.OK: 0, Verdict.CHECK: 1, Verdict.DRIFT: 2, Verdict.MISSING: 3}

_HEADINGS = {
    Status.MISSING: "MISSING: not in your local concept table",
    Status.INVALID: "DRIFT: deprecated or replaced (invalid_reason set)",
    Status.NON_STANDARD: "DRIFT: valid but not standard",
    Status.CLASSIFICATION: "CHECK: classification concepts (standard_concept = 'C')",
}
_SUMMARY_WORDS = {
    Status.OK: "standard",
    Status.CLASSIFICATION: "classification",
    Status.NON_STANDARD: "not standard",
    Status.INVALID: "invalid",
    Status.MISSING: "missing",
}


@dataclass(frozen=True)
class ConceptFacts:
    """The local ``concept`` row for one id."""

    concept_id: int
    concept_name: str
    domain_id: str
    vocabulary_id: str
    concept_class_id: str
    standard_concept: str | None
    invalid_reason: str | None

    @property
    def status(self) -> Status:
        if self.invalid_reason:
            return Status.INVALID
        if self.standard_concept == "S":
            return Status.OK
        if self.standard_concept == "C":
            return Status.CLASSIFICATION
        return Status.NON_STANDARD


@dataclass(frozen=True)
class Replacement:
    """A valid ``Maps to`` or ``Concept replaced by`` target for a drifted id."""

    relationship_id: str
    concept_id: int
    concept_name: str
    standard_concept: str | None


class ConceptLookup(Protocol):
    def concepts(self, concept_ids: Collection[int]) -> Mapping[int, ConceptFacts]: ...

    def replacements(
        self, concept_ids: Collection[int]
    ) -> Mapping[int, Sequence[Replacement]]: ...

    def vocabulary_version(self) -> str | None: ...


@dataclass(frozen=True)
class ConceptFinding:
    concept_id: int
    status: Status
    facts: ConceptFacts | None
    replacements: tuple[Replacement, ...]
    refs: tuple[ConceptRef, ...]
    runtime_paths: tuple[str, ...]

    @property
    def label(self) -> str | None:
        return next((ref.label for ref in self.refs if ref.label), None)


@dataclass(frozen=True)
class AuditReport:
    source: str
    vocabulary_version: str | None
    findings: Mapping[int, ConceptFinding]
    value_sets: Mapping[str, Mapping[str, frozenset[int]]]
    files: Mapping[str, frozenset[int]]
    reference_count: int

    def verdict(self, concept_ids: Iterable[int]) -> Verdict:
        return max(
            (_VERDICT_OF[self.findings[cid].status] for cid in concept_ids),
            key=_SEVERITY.__getitem__,
            default=Verdict.OK,
        )

    def problems(self, concept_ids: Iterable[int]) -> list[int]:
        return sorted(
            cid for cid in set(concept_ids) if self.findings[cid].status is not Status.OK
        )


def build_report(
    refs: Sequence[ConceptRef],
    lookup: ConceptLookup,
    *,
    value_sets: Mapping[str, Mapping[str, frozenset[int]]],
    source: str,
) -> AuditReport:
    """Look every referenced id up once and classify it."""
    refs_by_id: dict[int, list[ConceptRef]] = defaultdict(list)
    files: dict[str, set[int]] = defaultdict(set)
    for ref in refs:
        refs_by_id[ref.concept_id].append(ref)
        files[ref.file].add(ref.concept_id)

    paths_by_id: dict[int, list[str]] = defaultdict(list)
    for vs_name, units in value_sets.items():
        for unit_name, ids in units.items():
            for cid in ids:
                paths_by_id[cid].append(f"runtime.{vs_name}.{unit_name}")

    all_ids = set(refs_by_id) | set(paths_by_id)
    facts = lookup.concepts(all_ids)
    drifted = [
        cid
        for cid, row in facts.items()
        if row.status in (Status.NON_STANDARD, Status.INVALID)
    ]
    replacements = lookup.replacements(drifted) if drifted else {}

    findings = {
        cid: ConceptFinding(
            concept_id=cid,
            status=facts[cid].status if cid in facts else Status.MISSING,
            facts=facts.get(cid),
            replacements=tuple(replacements.get(cid, ())),
            refs=tuple(refs_by_id.get(cid, ())),
            runtime_paths=tuple(sorted(paths_by_id.get(cid, ()))),
        )
        for cid in sorted(all_ids)
    }
    return AuditReport(
        source=source,
        vocabulary_version=lookup.vocabulary_version(),
        findings=findings,
        value_sets=value_sets,
        files={name: frozenset(ids) for name, ids in sorted(files.items())},
        reference_count=len(refs),
    )


def _plural(count: int, word: str) -> str:
    return f"{count} {word}{'' if count == 1 else 's'}"


def _section_line(report: AuditReport, name: str, ids: frozenset[int], width: int) -> str:
    verdict = report.verdict(ids)
    problems = report.problems(ids)
    detail = (
        _plural(len(ids), "concept")
        if not problems
        else f"{len(problems)} of {_plural(len(ids), 'concept')} need attention"
    )
    return f"  {verdict.value:<8} {name:<{width}}  {detail}"


def _status_counts(report: AuditReport, ids: Iterable[int]) -> str:
    counts: dict[Status, int] = defaultdict(int)
    for cid in ids:
        counts[report.findings[cid].status] += 1
    return ", ".join(
        f"{counts[status]} {_SUMMARY_WORDS[status]}"
        for status in Status
        if status is not Status.OK and counts[status]
    )


def _render_value_sets(report: AuditReport) -> list[str]:
    lines = ["Runtime value sets (omop_semantics.runtime.default_valuesets.runtime)"]
    width = max((len(name) for name in report.value_sets), default=0)
    for vs_name, units in report.value_sets.items():
        ids = frozenset().union(*units.values()) if units else frozenset()
        lines.append(_section_line(report, vs_name, ids, width))
        for unit_name, unit_ids in units.items():
            if report.problems(unit_ids):
                lines.append(
                    f"  {'':<8} {'':<{width}}    .{unit_name}: "
                    f"{_status_counts(report, unit_ids)}"
                )
    return lines


def _render_files(report: AuditReport) -> list[str]:
    names = [name for name in report.files if name != ENUMERATORS_FILE]
    lines = ["Registry instance files (src/omop_semantics/schema/instances)"]
    width = max((len(name) for name in names), default=0)
    lines.extend(_section_line(report, name, report.files[name], width) for name in names)
    return lines


def _describe_facts(facts: ConceptFacts) -> str:
    flags = f"standard_concept={facts.standard_concept or '-'}"
    if facts.invalid_reason:
        flags += f", invalid_reason={facts.invalid_reason}"
    return (
        f'"{facts.concept_name}" · {facts.vocabulary_id} · {facts.domain_id} · '
        f"{facts.concept_class_id} · {flags}"
    )


def _render_finding(finding: ConceptFinding) -> list[str]:
    label = f"  {finding.label}" if finding.label else ""
    lines = [f"  {finding.concept_id}{label}"]
    if finding.facts is not None:
        lines.append(f"      local   {_describe_facts(finding.facts)}")
    for rep in finding.replacements:
        lines.append(
            f'      fix?    {rep.relationship_id} -> {rep.concept_id} "{rep.concept_name}" '
            f"(standard_concept={rep.standard_concept or '-'})"
        )
    if finding.status in (Status.NON_STANDARD, Status.INVALID) and not finding.replacements:
        lines.append("      fix?    no valid 'Maps to' or 'Concept replaced by' in your vocabulary")
    for ref in finding.refs:
        anchor = "  [anchor: descendants expand from it]" if ref.anchor else ""
        lines.append(f"      at      {ref.location} ({ref.owner}){anchor}")
    for path in finding.runtime_paths:
        lines.append(f"      used by {path}")
    return lines


def _render_problems(report: AuditReport) -> list[str]:
    by_status: dict[Status, list[ConceptFinding]] = defaultdict(list)
    for finding in report.findings.values():
        if finding.status is not Status.OK:
            by_status[finding.status].append(finding)
    if not by_status:
        return ["Every concept is present, valid and standard in your local vocabulary."]
    lines = ["Concepts needing attention"]
    for status in (Status.MISSING, Status.INVALID, Status.NON_STANDARD, Status.CLASSIFICATION):
        group = by_status.get(status)
        if not group:
            continue
        lines += ["", f"{_HEADINGS[status]} ({len(group)})"]
        for finding in group:
            lines += _render_finding(finding)
    return lines


def render_text(report: AuditReport) -> str:
    """Render the report as plain text for a terminal or a file."""
    ids = report.findings.keys()
    ok = sum(1 for f in report.findings.values() if f.status is Status.OK)
    others = _status_counts(report, ids)
    version = report.vocabulary_version or "unknown (no 'None' row in vocabulary)"
    lines = [
        "omop-semantics concept audit (read-only: nothing was changed)",
        "",
        f"Vocabulary:  {report.source}",
        f"Version:     {version}",
        f"Checked:     {_plural(len(ids), 'distinct concept')} from "
        f"{_plural(report.reference_count, 'reference')} in "
        f"{_plural(len(report.files), 'instance file')}",
        f"Result:      {ok} standard" + (f", {others}" if others else ""),
        "",
        "OK = all standard and valid; CHECK = classification concepts only;",
        "DRIFT = deprecated, replaced or non-standard; MISSING = absent from your build.",
        "Only the sections your pipeline uses matter; the rest can be ignored.",
        "",
        *_render_value_sets(report),
        "",
        *_render_files(report),
        "",
        *_render_problems(report),
    ]
    return "\n".join(lines) + "\n"


# --- Vocabulary lookups through omop-alchemy ---------------------------------

REPLACED_BY = "Concept replaced by"


class AlchemyConceptLookup:
    """A :class:`ConceptLookup` over omop-alchemy's vocabulary models."""

    def __init__(self, engine: sa.Engine) -> None:
        self._engine = engine

    def concepts(self, concept_ids: Collection[int]) -> Mapping[int, ConceptFacts]:
        if not concept_ids:
            return {}
        import sqlalchemy as sa
        from omop_alchemy.cdm.model.flags import normalised_flag
        from omop_alchemy.cdm.model.vocabulary import Concept

        statement = sa.select(Concept).where(Concept.concept_id.in_(sorted(concept_ids)))
        with self._session() as session:
            return {
                concept.concept_id: ConceptFacts(
                    concept_id=concept.concept_id,
                    concept_name=concept.concept_name,
                    domain_id=concept.domain_id,
                    vocabulary_id=concept.vocabulary_id,
                    concept_class_id=concept.concept_class_id,
                    standard_concept=normalised_flag(concept.standard_concept),
                    invalid_reason=normalised_flag(concept.invalid_reason),
                )
                for concept in session.scalars(statement)
            }

    def replacements(
        self, concept_ids: Collection[int]
    ) -> Mapping[int, Sequence[Replacement]]:
        from omop_alchemy.cdm.model.flags import normalised_flag

        found: dict[int, list[Replacement]] = defaultdict(list)
        if not concept_ids:  # an empty mapping spec selects every source
            return found
        with self._session() as session:
            for row in session.execute(self._maps_to(concept_ids)):
                found[row.source_concept_id].append(
                    Replacement("Maps to", row.standard_concept_id, row.standard_concept_name, "S")
                )
            for row in session.execute(self._replaced_by(concept_ids)):
                found[row.source].append(
                    Replacement(
                        REPLACED_BY, row.target, row.name, normalised_flag(row.standard_concept)
                    )
                )
        for replacements in found.values():
            replacements.sort(key=lambda r: (r.relationship_id, r.concept_id))
        return found

    def vocabulary_version(self) -> str | None:
        import sqlalchemy as sa
        from omop_alchemy.cdm.model.vocabulary import Vocabulary

        with self._session() as session:
            return session.scalar(
                sa.select(Vocabulary.vocabulary_version).where(
                    Vocabulary.vocabulary_id == "None"
                )
            )

    def _session(self):
        import sqlalchemy.orm as so

        return so.Session(self._engine)

    @staticmethod
    def _maps_to(concept_ids: Collection[int]) -> sa.Select[Any]:
        """Valid ``Maps to`` targets that are standard and valid, self-maps left out."""
        import sqlalchemy as sa
        from omop_alchemy.toolkit.core.concepts import (
            StandardConceptMappingSpec,
            standard_concept_mapping_select,
        )

        spec = StandardConceptMappingSpec(source_concept_ids=tuple(sorted(concept_ids)))
        mapping = standard_concept_mapping_select(spec).subquery()
        return sa.select(mapping).where(
            mapping.c.source_concept_id != mapping.c.standard_concept_id
        )

    @staticmethod
    def _replaced_by(concept_ids: Collection[int]) -> sa.Select[Any]:
        """Valid ``Concept replaced by`` targets, standard or not."""
        import sqlalchemy as sa
        import sqlalchemy.orm as so
        from omop_alchemy.cdm.model.vocabulary import Concept, Concept_Relationship

        target = so.aliased(Concept, name="replacement")
        return (
            sa.select(
                Concept_Relationship.concept_id_1.label("source"),
                target.concept_id.label("target"),
                target.concept_name.label("name"),
                target.standard_concept.label("standard_concept"),
            )
            .join(target, target.concept_id == Concept_Relationship.concept_id_2)
            .where(
                Concept_Relationship.concept_id_1.in_(sorted(concept_ids)),
                Concept_Relationship.concept_id_1 != Concept_Relationship.concept_id_2,
                Concept_Relationship.relationship_id == REPLACED_BY,
                Concept_Relationship.is_valid_expr(),
            )
        )


def open_vocabulary_engine(database: str | None = None) -> tuple[sa.Engine, str]:
    """Return ``(vocab_engine, description)`` for the stack config's CDM database.

    Uses omop-alchemy's ``cdm_db`` (``[tools.omop_alchemy]``) unless ``database``
    names another entry. Schema claims are checked, never written.
    """
    from omop_alchemy.config import create_cdm_engines, get_cdm_context

    _config, resolved = get_cdm_context(database)
    primary, vocab = create_cdm_engines(resolved, register_claims=False)
    if primary is not vocab:
        primary.dispose()
    name = database or _config.cdm_db
    return vocab, f"stack config database {name!r} (vocab schema {resolved.vocab_schema!r})"


# --- Command line ---------------------------------------------------------------


def _fail(message: str) -> int:
    print(f"audit_concepts: {message}", file=sys.stderr)
    return 2


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="audit_concepts.py",
        description=(
            "Check every concept id bundled with omop-semantics against your local "
            "OMOP vocabulary: is it present, valid and standard? Read-only; prints a "
            "report and exits 0 once it can connect."
        ),
    )
    parser.add_argument(
        "--database",
        help="stack-config database entry (default: omop-alchemy's cdm_db)",
    )
    args = parser.parse_args(argv)

    try:
        from sqlalchemy.exc import SQLAlchemyError
    except ImportError:
        return _fail("needs omop-alchemy: run with `uv run --group audit scripts/audit_concepts.py`")

    from omop_semantics.runtime.default_valuesets import runtime

    try:
        engine, source = open_vocabulary_engine(args.database)
    except ImportError as exc:
        if (exc.name or "").startswith("omop_alchemy"):
            return _fail("needs omop-alchemy: run with `uv run --group audit scripts/audit_concepts.py`")
        return _fail(f"the database driver for your connection is not installed ({exc})")
    except (RuntimeError, TypeError, ValueError) as exc:
        return _fail(f"could not resolve the vocabulary database: {exc}")

    try:
        report = build_report(
            collect_concept_refs(),
            AlchemyConceptLookup(engine),
            value_sets=runtime_concept_ids(runtime),
            source=source,
        )
    except SQLAlchemyError as exc:
        first_line = str(exc).splitlines()[0] if str(exc) else type(exc).__name__
        return _fail(f"could not read the vocabulary tables from {source}: {first_line}")
    finally:
        engine.dispose()

    sys.stdout.write(render_text(report))
    return 0


if __name__ == "__main__":
    sys.exit(main())
