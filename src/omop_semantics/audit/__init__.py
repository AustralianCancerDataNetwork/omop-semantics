"""Audit the bundled concept ids against a local OMOP vocabulary.

Run ``omop-semantics audit-concepts`` (needs the ``audit`` extra). The report
says, per runtime value set and per instance file, whether every concept is
present, valid and standard in your local build. It never fails on findings.

This package's root imports no database code, so the pure pieces
(:func:`collect_concept_refs`, :func:`build_report`, :func:`render_text`)
work on a base install with any :class:`ConceptLookup`.
"""

from omop_semantics.audit.references import (
    ConceptRef,
    collect_concept_refs,
    runtime_concept_ids,
)
from omop_semantics.audit.report import (
    AuditReport,
    ConceptFacts,
    ConceptFinding,
    ConceptLookup,
    Replacement,
    Status,
    Verdict,
    build_report,
    render_text,
)

__all__ = [
    "AuditReport",
    "ConceptFacts",
    "ConceptFinding",
    "ConceptLookup",
    "ConceptRef",
    "Replacement",
    "Status",
    "Verdict",
    "build_report",
    "collect_concept_refs",
    "render_text",
    "runtime_concept_ids",
]
