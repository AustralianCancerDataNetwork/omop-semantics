"""Type-checked: group attributes are RuntimeGroup, never int."""

from typing import assert_type

from omop_semantics.runtime import RuntimeGroup
from omop_semantics.runtime.default_valuesets import runtime

assert_type(
    runtime.condition_modifiers.metastatic_disease_concepts.metastatic_disease_concepts,
    RuntimeGroup,
)
assert_type(runtime.sact.sact_drug_classification.sact_drug_classification, RuntimeGroup)
