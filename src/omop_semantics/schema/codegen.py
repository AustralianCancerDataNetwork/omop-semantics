"""Generate the committed LinkML models and the shape authoring schema.

Replaces the removed ``runtime/utils.py::generate_pydantic_from_linkml`` (which shelled out to
``uv run gen-pydantic``). Uses the LinkML :class:`PydanticGenerator` API directly, so the generation
options live in code (single source of truth) and the output is reproducible against the pinned
linkml version - no remembered CLI flags.

CLI (wired via ``omop-semantics`` console script)::

    omop-semantics gen-models           # rewrite the committed artifacts
    omop-semantics gen-models --check   # exit non-zero if an artifact is stale
    omop-semantics gen-models --out DIR # write every artifact to DIR
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from contextlib import contextmanager
from pathlib import Path

try:
    from linkml.generators.pydanticgen import PydanticGenerator
except ImportError as exc:  # pragma: no cover - exercised only without the extra
    raise ImportError(
        "omop-semantics gen-models needs LinkML: install omop-semantics[codegen]"
    ) from exc

from omop_semantics.schema import importmap
from omop_semantics.utils.paths import BASE_DIR

# Repo root (.../omop-semantics). Generation runs with cwd here and passes repo-root-relative schema
# paths, so the ``source_file`` stamp baked into each module is portable (not machine-specific).
REPO_ROOT = BASE_DIR.parent.parent
GENERATED_DIR = BASE_DIR / "schema" / "generated_models"
AUTHORING_SCHEMA_FILENAME = "omop_shape.schema.json"

# Empty-list-for-multivalued behaviour.
#   False -> linkml >=1.11 default: optional multivalued slots default to ``None``.
#   True  -> pre-1.11 style: default ``[]`` plus a ``treat_empty_lists_as_none`` serializer.
# The runtime reads these collections defensively (``x or []``), so ``None`` is safe; we adopt the
# current toolchain default. Change in ONE place if the project ever wants the old style back.
EMPTY_LIST_FOR_MULTIVALUED = False

# Generated module -> source schema, as paths RELATIVE TO REPO_ROOT.
# ``omop_semantic_registry`` is the primary runtime module: its schema imports the full tree
# (omop_semantic_registry -> omop_templates -> omop_base + omop_profiles), so one regen covers all of them.
# ``template_set`` is intentionally excluded: it is imported nowhere (vestigial).
GEN_TARGETS: dict[str, str] = {
    "omop_semantic_registry": "src/omop_semantics/schema/configuration/core/omop_semantic_registry.yaml",
    "omop_named_sets": "src/omop_semantics/schema/configuration/core/omop_named_sets.yaml",
    "omop_unknowns": "src/omop_semantics/schema/configuration/core/omop_unknowns.yaml",
    "omop_links": "src/omop_semantics/schema/configuration/core/omop_links.yaml",
}


@contextmanager
def _chdir(path: Path):
    prev = Path.cwd()
    os.chdir(path)
    try:
        yield
    finally:
        os.chdir(prev)


def render_module(schema_rel: str) -> str:
    """Return the generated pydantic module source for one schema (path relative to REPO_ROOT)."""
    with _chdir(REPO_ROOT):
        return PydanticGenerator(
            schema_rel,
            importmap=importmap(),
            empty_list_for_multivalued_slots=EMPTY_LIST_FOR_MULTIVALUED,
        ).serialize()


def generate_models(out_dir: Path | None = None) -> list[Path]:
    """Generate every committed pydantic module. Returns the written paths."""
    target_dir = out_dir or GENERATED_DIR
    target_dir.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []
    for module, schema_rel in GEN_TARGETS.items():
        path = target_dir / f"{module}.py"
        path.write_text(render_module(schema_rel))
        written.append(path)
    return written


def check_models() -> list[str]:
    """Return the names of any committed modules that differ from a fresh generation."""
    return [
        module
        for module, schema_rel in GEN_TARGETS.items()
        if (GENERATED_DIR / f"{module}.py").read_text() != render_module(schema_rel)
    ]


def _sync_authoring_schema(out_dir: Path | None, *, check: bool) -> bool:
    if out_dir is None:
        docs_dir = REPO_ROOT / "docs"
        if not docs_dir.is_dir():
            print(
                "Skipping the shape authoring schema because the docs directory is unavailable.",
                file=sys.stderr,
            )
            return True
        out_dir = docs_dir / "schemas"

    from omop_semantics.projection.models import OmopShape

    path = out_dir / AUTHORING_SCHEMA_FILENAME
    contents = json.dumps(OmopShape.model_json_schema(), indent=2) + "\n"
    if check:
        return path.is_file() and path.read_text(encoding="utf-8") == contents
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(contents, encoding="utf-8")
    print(f"wrote {path}")
    return True


def cli(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="omop-semantics gen-models",
        description="Generate the committed LinkML models and shape authoring schema.",
    )
    parser.add_argument(
        "--out", type=Path, help="Write all generated artifacts to this directory."
    )
    parser.add_argument(
        "--check",
        action="store_true",
        help="Do not write. Exit 1 if a committed artifact differs from a fresh generation.",
    )
    args = parser.parse_args(argv)

    if not (REPO_ROOT / "src" / "omop_semantics").is_dir():
        print(
            "Skipping model generation and the shape authoring schema because the source checkout is unavailable.",
            file=sys.stderr,
        )
        return 0

    if args.check:
        drift = [f"{module}.py" for module in check_models()]
        if not _sync_authoring_schema(None, check=True):
            drift.append(AUTHORING_SCHEMA_FILENAME)
        for filename in drift:
            print(
                f"DRIFT: {filename} is out of sync - run `omop-semantics gen-models`",
                file=sys.stderr,
            )
        return 1 if drift else 0

    for path in generate_models(args.out):
        print(f"wrote {path}")
    _sync_authoring_schema(args.out, check=False)
    return 0


if __name__ == "__main__":
    sys.exit(cli())
