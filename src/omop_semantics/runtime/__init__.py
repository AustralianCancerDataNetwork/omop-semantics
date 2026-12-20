"""
Public runtime exports for `omop_semantics`.

Use this package when you need compiled templates, profile inspection, or
YAML loading helpers. For the default named-id surface, import ``runtime``
from ``omop_semantics.runtime.default_valuesets``; the value-set runtime
classes live in ``omop_semantics.runtime.value_sets``.
"""

from .instance_loader import load_registry_fragment, merge_registry_fragments
from .renderers import render_profile_groups, render_registry_fragment
from .resolver import (
    OmopRegistryRuntime,
    OmopSemanticEngine,
    OmopSemanticResolver,
    OmopTemplateRuntime,
    RuntimeTemplate,
    SemanticProfileRuntime,
)
from .value_sets import (
    ConceptGroupAnchors,
    RuntimeEnum,
    RuntimeGroup,
    RuntimeSemanticUnit,
    RuntimeValueSet,
    RuntimeValueSets,
)

__all__ = [
    "ConceptGroupAnchors",
    "OmopRegistryRuntime",
    "OmopSemanticEngine",
    "OmopSemanticResolver",
    "OmopTemplateRuntime",
    "RuntimeEnum",
    "RuntimeGroup",
    "RuntimeSemanticUnit",
    "RuntimeTemplate",
    "RuntimeValueSet",
    "RuntimeValueSets",
    "SemanticProfileRuntime",
    "load_registry_fragment",
    "merge_registry_fragments",
    "render_profile_groups",
    "render_registry_fragment",
]
