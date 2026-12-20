"""``omop-semantics audit-concepts``: report concept drift against a local vocabulary."""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence

from omop_semantics.audit.references import collect_concept_refs, runtime_concept_ids
from omop_semantics.audit.report import build_report, render_text

_EXTRA_MODULES = {"oa_configurator", "sqlalchemy"}


def _fail(message: str) -> int:
    print(f"audit-concepts: {message}", file=sys.stderr)
    return 2


def cli(argv: Sequence[str]) -> int:
    """Print the audit report.

    Exits 0 whenever a report is produced, whatever it finds: not every
    pipeline uses every section, so drift is information, not failure. Exits 2
    only when the vocabulary cannot be reached at all.
    """
    parser = argparse.ArgumentParser(
        prog="omop-semantics audit-concepts",
        description=(
            "Check every concept id bundled with omop-semantics against your "
            "local OMOP vocabulary: is it present, valid and standard? "
            "Read-only; prints a report and always exits 0 once it can connect."
        ),
    )
    parser.add_argument(
        "--database",
        help=(
            "oa-configurator database entry to check against "
            "(default: [tools.omop_semantics].cdm_db, which defaults to 'cdm_db')"
        ),
    )
    args = parser.parse_args(argv)

    try:
        from oa_configurator import ConfigurationError
        from sqlalchemy.exc import SQLAlchemyError

        from omop_semantics.audit.vocabulary import SqlConceptLookup, open_vocabulary_engine
    except ImportError as exc:
        if exc.name not in _EXTRA_MODULES:
            raise
        return _fail("needs the audit extra: pip install 'omop-semantics[audit]'")

    from omop_semantics.runtime.default_valuesets import runtime

    try:
        engine, source = open_vocabulary_engine(args.database)
    except FileNotFoundError:
        return _fail(
            "no oa-configurator stack config found and ENGINE_CDM/ENGINE is unset. "
            "Run `omop-config configure omop_semantics`, or set ENGINE_CDM to a "
            "SQLAlchemy URL for your vocabulary database."
        )
    except (ConfigurationError, ValueError) as exc:
        return _fail(f"could not resolve the vocabulary database: {exc}")
    except ImportError as exc:
        return _fail(
            f"the database driver for your connection is not installed ({exc}). "
            "Postgres: pip install 'oa-configurator[postgres]'; "
            "DuckDB: pip install 'oa-configurator[duckdb]'."
        )

    try:
        report = build_report(
            collect_concept_refs(),
            SqlConceptLookup(engine),
            value_sets=runtime_concept_ids(runtime),
            source=source,
        )
    except SQLAlchemyError as exc:
        first_line = str(exc).splitlines()[0] if str(exc) else type(exc).__name__
        return _fail(f"could not read the vocabulary tables from {source}: {first_line}")
    finally:
        engine.dispose()

    sys.stdout.write(render_text(report))
    return 0


__all__ = ["cli"]
