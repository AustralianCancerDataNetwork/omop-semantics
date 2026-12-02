"""Row fragments and structured validation results."""

from collections.abc import Mapping
from dataclasses import asdict, dataclass
from datetime import date
from enum import StrEnum
from typing import Any, Literal, Protocol

from omop_semantics.links import LinkMechanism
from omop_semantics.profiles import ProjectedOutputRow
from omop_semantics.schema.generated_models.omop_semantic_registry import CdmTable
from omop_semantics.unknowns import UnknownReason

from .models import ConstraintKind, SpecialMode


class ProjectionStatus(StrEnum):
    ok = "ok"
    partial = "partial"
    suppressed = "suppressed"
    invalid = "invalid"


class CheckStatus(StrEnum):
    passed = "passed"
    deferred = "deferred"
    failed = "failed"


type ClosedAnswerList = frozenset[int] | Literal[CheckStatus.deferred] | None


class VocabularyOracle(Protocol):
    def is_descendant(self, concept_id: int, ancestor_id: int) -> bool: ...
    def is_standard(self, concept_id: int) -> bool: ...
    def domain_of(self, concept_id: int) -> str | None: ...
    def reverse_relationship_concept_id(self, concept_id: int) -> int | None: ...
    def domain_concept_id(self, domain_id: str) -> int | None: ...

    def closed_answer_concept_ids(self, question_concept_id: int) -> ClosedAnswerList:
        """Return closed Has Answer targets, None for no closed list, or deferred."""
        ...


class CheckOrigin(StrEnum):
    cdm = "cdm"
    shape = "shape"


class IssueCode(StrEnum):
    missing_input = "missing_input"
    invalid_input = "invalid_input"
    unmapped_code = "unmapped_code"
    missing_link_target = "missing_link_target"
    unresolved_link_vocabulary = "unresolved_link_vocabulary"
    special_value_failed = "special_value_failed"


@dataclass(frozen=True)
class ConstraintCheck:
    row: str
    slot: str
    kind: ConstraintKind
    concept_id: int
    reference: str | None
    status: CheckStatus
    origin: CheckOrigin


@dataclass(frozen=True)
class ProjectionIssue:
    row: str
    slot: str
    code: IssueCode


@dataclass(frozen=True)
class ValueDecision:
    row: str
    mode: SpecialMode
    source_code: str | None
    reason: UnknownReason | None = None


@dataclass(frozen=True)
class LinkDecision:
    """A local link whose target prevented the link from being emitted."""

    source: str
    target: str
    suppressed_source: bool
    target_state: str = "suppressed"


@dataclass(frozen=True)
class BoundRow:
    """A previously materialized CDM row supplied through a binding."""

    table: str
    id: int

    def __post_init__(self) -> None:
        if type(self.id) is not int or self.id <= 0:
            raise ValueError("BoundRow needs a positive CDM row id")


@dataclass(frozen=True)
class LocalRow:
    """A projected row whose CDM identifier is assigned by the caller."""

    row: str


@dataclass(frozen=True)
class EventLink:
    source: str
    target: BoundRow | LocalRow
    mechanism: LinkMechanism
    field_concept_id: int

    @property
    def fields(self) -> dict[str, int | LocalRow]:
        event_id = self.target.id if isinstance(self.target, BoundRow) else self.target
        return {
            self.mechanism.event_id_column: event_id,
            self.mechanism.field_concept_column: self.field_concept_id,
        }

    def to_dict(self) -> dict[str, Any]:
        return {
            "source": self.source,
            "target": asdict(self.target),
            "mechanism": self.mechanism.name,
            "table": self.mechanism.linking_table,
            "fields": _link_fields_to_dict(self.fields),
        }


@dataclass(frozen=True)
class FactRelationshipLink:
    """A pair of directed rows for the CDM fact_relationship table."""

    source: str
    target: BoundRow | LocalRow
    relationship_concept_id: int
    reverse_relationship_concept_id: int
    source_domain_concept_id: int
    target_domain_concept_id: int

    @property
    def rows(self) -> tuple[dict[str, int | LocalRow], dict[str, int | LocalRow]]:
        source_id = LocalRow(self.source)
        target_id = self.target.id if isinstance(self.target, BoundRow) else self.target
        return (
            {
                "domain_concept_id_1": self.source_domain_concept_id,
                "fact_id_1": source_id,
                "domain_concept_id_2": self.target_domain_concept_id,
                "fact_id_2": target_id,
                "relationship_concept_id": self.relationship_concept_id,
            },
            {
                "domain_concept_id_1": self.target_domain_concept_id,
                "fact_id_1": target_id,
                "domain_concept_id_2": self.source_domain_concept_id,
                "fact_id_2": source_id,
                "relationship_concept_id": self.reverse_relationship_concept_id,
            },
        )

    def to_dict(self) -> dict[str, Any]:
        table = CdmTable.fact_relationship.value
        return {
            "source": self.source,
            "target": asdict(self.target),
            "mechanism": table,
            "table": table,
            "rows": [_link_fields_to_dict(row) for row in self.rows],
        }


def _link_fields_to_dict(fields: Mapping[str, int | LocalRow]) -> dict[str, Any]:
    return {
        key: asdict(value) if isinstance(value, LocalRow) else value
        for key, value in fields.items()
    }


InputNamespace = Literal["role", "context"]


@dataclass(frozen=True)
class FixedInputUse:
    """A fixed registry concept read during projection."""

    namespace: InputNamespace
    name: str
    reference: str
    concept_id: int


@dataclass(frozen=True)
class EstimatedDate:
    """Date parts and the original and final estimates for an emitted row."""

    row: str
    slot: str
    source_index: int
    known_parts: Mapping[str, int]
    unknown_codes: Mapping[str, str]
    imputed_parts: Mapping[str, int]
    dropped_day: int | None
    estimated_date: date
    final_date: date

    def to_dict(self) -> dict[str, Any]:
        return {
            "row": self.row,
            "slot": self.slot,
            "source_index": self.source_index,
            "known_parts": dict(self.known_parts),
            "unknown_codes": dict(self.unknown_codes),
            "imputed_parts": dict(self.imputed_parts),
            "dropped_day": self.dropped_day,
            "estimated_date": self.estimated_date.isoformat(),
            "final_date": self.final_date.isoformat(),
        }


@dataclass(frozen=True)
class ProjectionResult:
    shape: str
    shape_version: str
    registry_version: str
    status: ProjectionStatus
    rows: tuple[ProjectedOutputRow, ...]
    links: tuple[EventLink | FactRelationshipLink, ...]
    constraint_checks: tuple[ConstraintCheck, ...]
    issues: tuple[ProjectionIssue, ...]
    value_decisions: tuple[ValueDecision, ...]
    link_decisions: tuple[LinkDecision, ...]
    shape_source: str
    maps: Mapping[str, str]
    fixed_inputs: tuple[FixedInputUse, ...]
    estimated_dates: tuple[EstimatedDate, ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "shape": self.shape,
            "shape_version": self.shape_version,
            "registry_version": self.registry_version,
            "shape_source": self.shape_source,
            "maps": dict(self.maps),
            "fixed_inputs": [asdict(item) for item in self.fixed_inputs],
            "estimated_dates": [item.to_dict() for item in self.estimated_dates],
            "status": self.status.value,
            "rows": [
                {
                    "row_id": row.row_id,
                    "profile": row.profile.name,
                    "cdm_table": row.profile.cdm_table,
                    **(
                        {"value_rank": row.value_rank}
                        if row.value_rank is not None
                        else {}
                    ),
                    "fields": {
                        key: value.isoformat() if isinstance(value, date) else value
                        for key, value in row.fields.items()
                    },
                }
                for row in self.rows
            ],
            "links": [link.to_dict() for link in self.links],
            "constraint_checks": [asdict(check) for check in self.constraint_checks],
            "issues": [asdict(issue) for issue in self.issues],
            "value_decisions": [asdict(decision) for decision in self.value_decisions],
            "link_decisions": [asdict(decision) for decision in self.link_decisions],
        }
