"""Classify bundled concept ids against a local vocabulary and render a report.

Nothing here touches a database: :class:`ConceptLookup` is the seam, and
``omop_semantics.audit.vocabulary`` supplies the SQL implementation.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Collection, Iterable, Mapping, Sequence
from dataclasses import dataclass
from enum import StrEnum
from typing import Protocol

from omop_semantics.audit.references import ConceptRef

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


__all__ = [
    "AuditReport",
    "ConceptFacts",
    "ConceptFinding",
    "ConceptLookup",
    "Replacement",
    "Status",
    "Verdict",
    "build_report",
    "render_text",
]
