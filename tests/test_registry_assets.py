"""Every shipped instance file has a documented loader, and the registry files load.

The registry files are the supported `OmopSemanticEngine.from_yaml_paths(registry_paths=...)`
inputs: each loads on its own and together with the others. A new instance file must be
added to one of the sets below, so it cannot ship without a loader and a test.
"""

from __future__ import annotations

import pytest

from omop_semantics import INSTANCE_DIR
from omop_semantics.runtime import OmopSemanticEngine
from omop_semantics.runtime.default_valuesets import runtime
from omop_semantics.runtime.instance_loader import load_symbol_module

REGISTRY_FILES = ("demographic.yaml", "genomic.yaml", "omop_staging.yaml")
SYMBOL_MODULES = ("profile_groups.yaml", "provider_specialty.yaml")
# Loaded by dedicated modules: value sets, profiles, shapes, unknowns, links, column domains.
RUNTIME_FILES = (
    "enumerators.yaml",
    "valuesets.yaml",
    "profiles.yaml",
    "shapes.yaml",
    "unknowns.yaml",
    "link_mechanisms.yaml",
    "cdm_column_domains.json",
)


def _engine(*names: str) -> OmopSemanticEngine:
    engine = OmopSemanticEngine.from_yaml_paths(
        registry_paths=[INSTANCE_DIR / name for name in names],
        profile_paths=[INSTANCE_DIR / name for name in SYMBOL_MODULES],
    )
    engine.registry_runtime.compile_index()
    return engine


def test_every_shipped_instance_file_has_a_loader() -> None:
    shipped = {p.name for p in INSTANCE_DIR.iterdir() if p.is_file()}
    assert shipped == set(REGISTRY_FILES) | set(SYMBOL_MODULES) | set(RUNTIME_FILES)


@pytest.mark.parametrize("name", REGISTRY_FILES)
def test_registry_file_loads_on_its_own(name: str) -> None:
    engine = _engine(name)
    assert engine.registry_runtime.template_names


def test_registry_files_load_together_without_name_clashes() -> None:
    engine = _engine(*REGISTRY_FILES)
    together = engine.registry_runtime.template_names
    separately = set().union(*(_engine(n).registry_runtime.template_names for n in REGISTRY_FILES))
    assert together == separately


def test_symbol_modules_load() -> None:
    for name in SYMBOL_MODULES:
        assert load_symbol_module(INSTANCE_DIR / name)


def test_registry_templates_write_to_the_table_their_concepts_belong_to() -> None:
    rt = _engine(*REGISTRY_FILES).registry_runtime
    for name in ("T Stage", "N Stage", "M Stage", "Group Stage", "ALK", "EGFR"):
        assert rt.get_runtime(name).cdm_profile.cdm_table == "measurement", name


def test_genomic_registry_matches_runtime_genomic_units() -> None:
    rt = _engine("genomic.yaml").registry_runtime
    genes = set().union(*(rt.get_runtime(n).entity_concept_ids for n in rt.template_names))
    assert genes == runtime.genomic.genomic_mapped_types.exact_ids
    for name in rt.template_names:
        assert rt.get_runtime(name).value_concept_ids == runtime.genomic.genomic_value_group.exact_ids
