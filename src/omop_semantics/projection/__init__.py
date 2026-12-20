"""Deterministic OMOP CDM projection from versioned shape catalogues."""

from collections.abc import Iterable, Mapping
from importlib.metadata import version
from importlib.resources import as_file
from importlib.resources.abc import Traversable
from pathlib import Path
from typing import Any

from pydantic import ValidationError
from ruamel.yaml import YAML, YAMLError

from omop_semantics.profiles import ProjectionProfileRuntime
from omop_semantics.runtime.default_valuesets import runtime
from omop_semantics.runtime.instance_loader import load_profiles
from omop_semantics.runtime.value_sets import RuntimeValueSets
from omop_semantics.utils.paths import instance_resource

from .binding import (
    BindingError,
    BindingIssue,
    BindingIssueCode,
    ResolvedBinding,
    column_issue,
    fixed_column_issues,
    resolve_binding,
)
from .column_checks import CachedVocabulary, static_column_checks
from .compiler import CompiledShape, ShapeCompiler
from .execution import project
from .models import OmopShape, ShapeBinding
from .result import (
    BoundRow,
    CheckOrigin,
    CheckStatus,
    ClosedAnswerList,
    ConstraintCheck,
    EstimatedDate,
    EventLink,
    FactRelationshipLink,
    FixedInputUse,
    IssueCode,
    LinkDecision,
    LocalRow,
    ProjectionIssue,
    ProjectionResult,
    ProjectionStatus,
    ValueDecision,
)
from .oracle import VocabularyOracle, check_vocabulary_oracle

__all__ = [
    "BindingError",
    "BindingIssue",
    "BindingIssueCode",
    "BoundRow",
    "CheckOrigin",
    "CheckStatus",
    "ClosedAnswerList",
    "ConstraintCheck",
    "EstimatedDate",
    "EventLink",
    "FactRelationshipLink",
    "FixedInputUse",
    "IssueCode",
    "LinkDecision",
    "LocalRow",
    "OmopShape",
    "ProjectionIssue",
    "ProjectionResult",
    "ProjectionStatus",
    "ShapeBinding",
    "ShapeLoadError",
    "ShapeRuntime",
    "ValueDecision",
    "VocabularyOracle",
    "check_vocabulary_oracle",
]


class ShapeLoadError(ValueError):
    def __init__(self, errors: list[str]) -> None:
        self.errors = tuple(errors)
        super().__init__("\n".join(errors))


def _validation_errors(key: str, raw: Any, exc: ValidationError) -> list[str]:
    errors = []
    for item in exc.errors(include_url=False):
        parts: list[str] = []
        value = raw
        for part in item["loc"]:
            if isinstance(part, int):
                value = (
                    value[part]
                    if isinstance(value, list) and part < len(value)
                    else None
                )
                row_name = (
                    value.get("id")
                    if parts == ["rows"] and isinstance(value, dict)
                    else None
                )
                if isinstance(row_name, str):
                    parts.append(row_name)
                else:
                    parts[-1] += f"[{part}]"
                continue
            if (
                isinstance(value, dict)
                and part not in value
                and part in (value.get("kind"), value.get("test"))
            ):
                # The validator includes union tags that do not exist as YAML keys.
                continue
            parts.append(part)
            value = value.get(part) if isinstance(value, dict) else None
        location = f"{key}.{'.'.join(parts)}" if parts else key
        errors.append(f"{location}: {item['msg']}")
    return errors


def _load_layer(
    path: Traversable,
    source: str,
    compiler: ShapeCompiler,
    compiled: dict[str, CompiledShape],
) -> list[str]:
    key = f"{source}: shapes"
    try:
        with path.open(encoding="utf-8") as stream:
            document = YAML(typ="safe").load(stream)
    except (OSError, UnicodeError, YAMLError) as exc:
        return [f"{key}: {exc}"]
    if (
        not isinstance(document, dict)
        or set(document) != {"shapes"}
        or not isinstance(document["shapes"], list)
    ):
        return [f"{key}: expected a catalogue containing a shapes list"]

    errors = []
    seen: set[str] = set()
    for index, raw in enumerate(document["shapes"]):
        name = raw.get("name") if isinstance(raw, dict) else None
        shape_key = f"{key}.{name}" if isinstance(name, str) else f"{key}[{index}]"
        try:
            shape = OmopShape.model_validate(raw)
        except ValidationError as exc:
            errors.extend(_validation_errors(shape_key, raw, exc))
            continue
        if shape.name in seen:
            errors.append(f"{shape_key}: duplicate shape in one layer")
            continue
        seen.add(shape.name)
        try:
            compiled[shape.name] = compiler.compile(shape, source)
        except ValueError as exc:
            errors.append(f"{shape_key}.{exc}")
    return errors


class ShapeRuntime:
    """Discover and project shapes compiled from the default and ordered site layers."""

    def __init__(
        self,
        compiled: Mapping[str, CompiledShape],
        oracle: VocabularyOracle | None,
        registry_version: str,
        registry: RuntimeValueSets,
    ) -> None:
        self._compiled = dict(compiled)
        if oracle is not None and not callable(
            getattr(oracle, "closed_answer_concept_ids", None)
        ):
            for name, shape in self._compiled.items():
                if any(
                    getattr(row.row.value, "check_answer_list", False)
                    for row in shape.rows
                ):
                    raise TypeError(
                        f"shape {name!r} enables check_answer_list, which requires "
                        "a vocabulary oracle with closed_answer_concept_ids()"
                    )
        self._oracle = CachedVocabulary(oracle) if oracle is not None else None
        self._static_issues: dict[str, tuple[BindingIssue, ...]] = {}
        self._registry = registry
        self.registry_version = registry_version

    @classmethod
    def from_yaml_paths(
        cls,
        site_paths: Iterable[str | Path | Traversable] = (),
        *,
        default_path: str | Path | Traversable | None = None,
        profiles: ProjectionProfileRuntime | None = None,
        registry: RuntimeValueSets = runtime,
        registry_version: str | None = None,
        oracle: VocabularyOracle | None = None,
        external_maps: Mapping[str, Mapping[str, int | float]] | None = None,
    ) -> "ShapeRuntime":
        if profiles is None:
            with as_file(instance_resource("profiles.yaml")) as path:
                profiles = ProjectionProfileRuntime(load_profiles(path))
        compiler = ShapeCompiler(profiles, registry, external_maps or {})
        compiled: dict[str, CompiledShape] = {}
        if default_path is None:
            default = instance_resource("shapes.yaml")
            default_source = "omop_semantics:schema/instances/shapes.yaml"
        else:
            default = (
                Path(default_path) if isinstance(default_path, str) else default_path
            )
            default_source = str(default_path)
        errors = _load_layer(default, default_source, compiler, compiled)
        for site in site_paths:
            path = Path(site) if isinstance(site, str) else site
            errors.extend(_load_layer(path, str(site), compiler, compiled))
        if errors:
            raise ShapeLoadError(errors)
        return cls(
            compiled,
            oracle,
            registry_version
            if registry_version is not None
            else version("omop-semantics"),
            registry,
        )

    def names(self) -> tuple[str, ...]:
        return tuple(sorted(self._compiled))

    def get(self, name: str) -> OmopShape:
        return self._compiled[name].shape

    def check_binding(self, binding: ShapeBinding) -> tuple[BindingIssue, ...]:
        _, issues = self._resolve_binding(binding)
        return issues

    def _resolve_binding(
        self, binding: ShapeBinding
    ) -> tuple[ResolvedBinding | None, tuple[BindingIssue, ...]]:
        compiled = self._compiled.get(binding.shape)
        if compiled is None:
            return None, (BindingIssue(BindingIssueCode.unknown_shape, binding.shape),)
        resolved, issues = resolve_binding(compiled, binding, self._registry)
        if self._oracle is None:
            return resolved, issues
        if binding.shape not in self._static_issues:
            self._static_issues[binding.shape] = tuple(
                column_issue(check)
                for check in static_column_checks(compiled, self._oracle)
                if check.status == CheckStatus.failed
            )
        return resolved, (
            *issues,
            *self._static_issues[binding.shape],
            *fixed_column_issues(compiled, resolved, self._oracle),
        )

    def project(
        self, binding: ShapeBinding, record: Mapping[str, Any]
    ) -> ProjectionResult:
        resolved, issues = self._resolve_binding(binding)
        if issues or resolved is None:
            raise BindingError(binding.shape, issues)
        return project(
            self._compiled[binding.shape],
            resolved,
            record,
            self._oracle,
            self.registry_version,
        )
