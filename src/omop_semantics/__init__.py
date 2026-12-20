"""
Top-level exports for `omop_semantics`.

Import from the package root for:

- fallback concepts and reason codes via ``UNKNOWN``
- path helpers via ``BASE_DIR``, ``SCHEMA_DIR``, and ``INSTANCE_DIR``

For runtime access, use the dedicated subpackages:

- ``from omop_semantics.runtime.default_valuesets import runtime``
- ``from omop_semantics.runtime import OmopSemanticEngine``
"""

from .unknowns import UNKNOWN, UnknownValue, UnknownReason
from .utils.paths import BASE_DIR, SCHEMA_DIR, INSTANCE_DIR

__all__ = [
    # unknowns — stable public surface
    "UNKNOWN",
    "UnknownValue",
    "UnknownReason",
    # path helpers
    "BASE_DIR",
    "SCHEMA_DIR",
    "INSTANCE_DIR",
]


_USAGE = """\
usage: omop-semantics <command> [options]

commands:
  importmap       write a LinkML importmap for the installed schemas
  gen-models      regenerate the committed models from the LinkML schema
                  (source checkout only; needs the ``codegen`` extra)

Run ``omop-semantics <command> --help`` for a command's options.
"""


def main(argv: "list[str] | None" = None) -> int:
    """Console entry point (``omop-semantics``)."""
    import sys

    argv = list(sys.argv[1:] if argv is None else argv)
    command, rest = (argv[0], argv[1:]) if argv else (None, [])
    if command == "audit-concepts":
        print(
            "audit-concepts moved out of the package in 1.0: from an omop-semantics "
            "checkout, run `uv run --group audit scripts/audit_concepts.py`.",
            file=sys.stderr,
        )
        return 2
    if command == "importmap":
        from omop_semantics.schema.imports import cli as importmap_cli

        return importmap_cli(rest)
    if command == "gen-models":
        try:
            from omop_semantics.schema.codegen import cli as gen_models_cli
        except ImportError as exc:
            print(exc, file=sys.stderr)
            return 2
        return gen_models_cli(rest)
    if command in ("-h", "--help"):
        print(_USAGE)
        return 0

    print(_USAGE, file=sys.stderr)
    return 2
