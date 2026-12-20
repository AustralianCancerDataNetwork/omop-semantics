"""Validate persisted wiring against a compiled catalogue."""

from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from enum import StrEnum

from omop_semantics.runtime.value_sets import RuntimeValueSets

from .column_checks import check_column_concept
from .compiler import CompiledShape, exact_concept_id
from .models import Input, RoleInput, ShapeBinding
from .result import (
    CheckStatus,
    ConstraintCheck,
    FixedInputUse,
    InputNamespace,
)
from .oracle import VocabularyOracle


class BindingIssueCode(StrEnum):
    unknown_shape = "unknown_shape"
    unknown_role = "unknown_role"
    unknown_context = "unknown_context"
    unbound_role = "unbound_role"
    unbound_context = "unbound_context"
    unknown_code_group = "unknown_code_group"
    unbound_code_group = "unbound_code_group"
    ambiguous_code = "ambiguous_code"
    unresolved_fixed_concept = "unresolved_fixed_concept"
    fixed_input_requires_concept_position = "fixed_input_requires_concept_position"
    invalid_column_concept = "invalid_column_concept"


@dataclass(frozen=True)
class BindingIssue:
    code: BindingIssueCode
    name: str
    check: ConstraintCheck | None = None

    def __str__(self) -> str:
        message = f"{self.code} {self.name!r}"
        if self.check is not None:
            message += f" (concept {self.check.concept_id} must be standard in {self.check.reference})"
        return message


class BindingError(ValueError):
    def __init__(self, shape: str, issues: tuple[BindingIssue, ...]) -> None:
        self.issues = issues
        detail = ", ".join(str(issue) for issue in issues)
        super().__init__(f"binding for {shape!r}: {detail}")


@dataclass(frozen=True)
class ResolvedBinding:
    inputs: Mapping[tuple[InputNamespace, str], str | FixedInputUse]
    codes: Mapping[str, tuple[str, ...]]


def _input_address(source: Input) -> tuple[InputNamespace, str]:
    if isinstance(source, RoleInput):
        return "role", source.role
    return "context", source.context


def column_issue(check: ConstraintCheck) -> BindingIssue:
    return BindingIssue(
        BindingIssueCode.invalid_column_concept, f"{check.row}.{check.slot}", check
    )


def fixed_column_issues(
    compiled: CompiledShape, binding: ResolvedBinding, oracle: VocabularyOracle
) -> Iterator[BindingIssue]:
    for row in compiled.rows:
        for slot, source in row.concept_inputs():
            bound = binding.inputs.get(_input_address(source))
            domains = row.column_domains.get(slot)
            if domains and isinstance(bound, FixedInputUse):
                check = check_column_concept(
                    row.row.id, slot, bound.concept_id, domains, oracle
                )
                if check.status == CheckStatus.failed:
                    yield column_issue(check)


def _resolve_fixed_concept(
    registry: RuntimeValueSets, reference: str, path: str, concept_position: bool
) -> int | BindingIssue:
    if not concept_position:
        return BindingIssue(
            BindingIssueCode.fixed_input_requires_concept_position, path
        )
    try:
        concept_id = exact_concept_id(registry, reference, path)
    except ValueError:
        concept_id = 0
    if concept_id <= 0:
        return BindingIssue(BindingIssueCode.unresolved_fixed_concept, path)
    return concept_id


def resolve_binding(
    compiled: CompiledShape, binding: ShapeBinding, registry: RuntimeValueSets
) -> tuple[ResolvedBinding, tuple[BindingIssue, ...]]:
    issues = list(check_compiled_binding(compiled, binding))
    inputs: dict[tuple[InputNamespace, str], str | FixedInputUse] = {}
    fixed_addresses = {
        _input_address(source) for source in compiled.fixed_concept_inputs
    }
    for namespace, entries, declared in (
        ("role", binding.roles, compiled.shape.roles),
        ("context", binding.context, compiled.shape.context),
    ):
        for name, source in entries.items():
            address = (namespace, name)
            if isinstance(source, str):
                inputs[address] = source
                continue
            if name not in declared:
                continue
            path = f"{namespace}.{name}"
            reference = source.fixed.concept
            concept_id = _resolve_fixed_concept(
                registry, reference, path, address in fixed_addresses
            )
            if isinstance(concept_id, BindingIssue):
                issues.append(concept_id)
                continue
            inputs[address] = FixedInputUse(namespace, name, reference, concept_id)
    return ResolvedBinding(inputs, binding.codes), tuple(issues)


def check_compiled_binding(
    compiled: CompiledShape, binding: ShapeBinding
) -> tuple[BindingIssue, ...]:
    shape = compiled.shape
    requirements = (
        (binding.roles, set(shape.roles), set(shape.optional_roles), "role"),
        (
            binding.context,
            set(shape.context),
            set(shape.optional_context),
            "context",
        ),
        (binding.codes, set(shape.code_groups), set(), "code_group"),
    )
    issues = []
    for supplied, declared, optional, kind in requirements:
        issues.extend(
            BindingIssue(BindingIssueCode(f"unknown_{kind}"), name)
            for name in sorted(supplied.keys() - declared)
        )
        issues.extend(
            BindingIssue(BindingIssueCode(f"unbound_{kind}"), name)
            for name in sorted(declared - supplied.keys() - optional)
        )
    seen: set[str] = set()
    ambiguous: set[str] = set()
    for group in shape.code_groups:
        codes = set(binding.codes.get(group, ()))
        ambiguous.update(seen & codes)
        seen.update(codes)
    issues.extend(
        BindingIssue(BindingIssueCode.ambiguous_code, code)
        for code in sorted(ambiguous)
    )
    return tuple(issues)
