"""The staging profile groups must anchor on the same concepts as the runtime.

`omop_staging.yaml` is a registry fragment with one template per T, N, M and
group stage, whose entity concept anchors each category; `staging.*_stage_concepts`
in `enumerators.yaml` defines the same categories for the runtime. Until 1.0, T1-T4 and TX in the profile pointed
at unrelated Cancer Modifier concepts (consecutive IDs after T0), which the
standard/active concept audit cannot catch.
"""

from __future__ import annotations

from ruamel.yaml import YAML

from omop_semantics import INSTANCE_DIR
from omop_semantics.runtime.default_valuesets import runtime

_RUNTIME_UNITS = (
    runtime.staging.t_stage_concepts,
    runtime.staging.n_stage_concepts,
    runtime.staging.m_stage_concepts,
    runtime.staging.group_stage_concepts,
)


def _runtime_by_label() -> dict[str, int]:
    out: dict[str, int] = {}
    for unit in _RUNTIME_UNITS:
        for group in unit.groups.values():
            for label, concept_id in group.parent_mapper().items():
                out[label.lower()] = concept_id
    return out


def _profile_by_label() -> dict[str, int]:
    doc = YAML(typ="safe").load((INSTANCE_DIR / "omop_staging.yaml").read_text())
    out: dict[str, int] = {}
    for group in doc["groups"]:
        for member in group["registry_members"]:
            for concept in member["entity_concept"].get("parent_concepts") or []:
                out[concept["label"].lower()] = concept["concept_id"]
    return out


def test_profile_staging_groups_match_runtime_staging_units() -> None:
    profile = _profile_by_label()
    expected = _runtime_by_label()

    assert profile, "no staging groups found in omop_staging.yaml"
    assert set(profile) == set(expected)
    mismatched = {
        label: (profile[label], expected[label])
        for label in profile
        if profile[label] != expected[label]
    }
    assert mismatched == {}
