"""Read-only lookups against a local OMOP vocabulary (needs the ``audit`` extra)."""

from __future__ import annotations

import os
from collections import defaultdict
from collections.abc import Collection, Iterator, Mapping, Sequence

import sqlalchemy as sa
from oa_configurator import (
    ConfigurationError,
    ResolvedCDMDatabase,
    Resolver,
    Role,
    load_stack_config,
)

from omop_semantics.audit.report import ConceptFacts, Replacement
from omop_semantics.config import OmopSemanticsConfig

# Only the columns the audit reads. The schema is the vocab role tag, which
# the engine's schema_translate_map turns into the physical vocab schema.
_metadata = sa.MetaData()
concept = sa.Table(
    "concept",
    _metadata,
    sa.Column("concept_id", sa.Integer, primary_key=True),
    sa.Column("concept_name", sa.String),
    sa.Column("domain_id", sa.String),
    sa.Column("vocabulary_id", sa.String),
    sa.Column("concept_class_id", sa.String),
    sa.Column("standard_concept", sa.String),
    sa.Column("invalid_reason", sa.String),
    schema=Role.VOCAB.value,
)
concept_relationship = sa.Table(
    "concept_relationship",
    _metadata,
    sa.Column("concept_id_1", sa.Integer, primary_key=True),
    sa.Column("concept_id_2", sa.Integer, primary_key=True),
    sa.Column("relationship_id", sa.String, primary_key=True),
    sa.Column("invalid_reason", sa.String),
    schema=Role.VOCAB.value,
)
vocabulary = sa.Table(
    "vocabulary",
    _metadata,
    sa.Column("vocabulary_id", sa.String, primary_key=True),
    sa.Column("vocabulary_version", sa.String),
    schema=Role.VOCAB.value,
)

REPLACEMENT_RELATIONSHIPS = ("Concept replaced by", "Maps to")
_CHUNK = 500


def _flag(value: str | None) -> str | None:
    """Athena loads store an absent flag as NULL or as an empty string."""
    value = (value or "").strip()
    return value or None


def _chunks(ids: Collection[int]) -> Iterator[list[int]]:
    ordered = sorted(ids)
    for start in range(0, len(ordered), _CHUNK):
        yield ordered[start : start + _CHUNK]


class SqlConceptLookup:
    """A :class:`~omop_semantics.audit.report.ConceptLookup` over a vocab engine."""

    def __init__(self, engine: sa.Engine) -> None:
        self._engine = engine

    def concepts(self, concept_ids: Collection[int]) -> Mapping[int, ConceptFacts]:
        found: dict[int, ConceptFacts] = {}
        with self._engine.connect() as conn:
            for chunk in _chunks(concept_ids):
                rows = conn.execute(
                    sa.select(concept).where(concept.c.concept_id.in_(chunk))
                )
                for row in rows:
                    found[row.concept_id] = ConceptFacts(
                        concept_id=row.concept_id,
                        concept_name=row.concept_name,
                        domain_id=row.domain_id,
                        vocabulary_id=row.vocabulary_id,
                        concept_class_id=row.concept_class_id,
                        standard_concept=_flag(row.standard_concept),
                        invalid_reason=_flag(row.invalid_reason),
                    )
        return found

    def replacements(
        self, concept_ids: Collection[int]
    ) -> Mapping[int, Sequence[Replacement]]:
        target = concept.alias("target")
        cr = concept_relationship
        found: dict[int, list[Replacement]] = defaultdict(list)
        with self._engine.connect() as conn:
            for chunk in _chunks(concept_ids):
                rows = conn.execute(
                    sa.select(
                        cr.c.concept_id_1,
                        cr.c.relationship_id,
                        target.c.concept_id,
                        target.c.concept_name,
                        target.c.standard_concept,
                    )
                    .join(target, target.c.concept_id == cr.c.concept_id_2)
                    .where(
                        cr.c.concept_id_1.in_(chunk),
                        cr.c.concept_id_1 != cr.c.concept_id_2,
                        cr.c.relationship_id.in_(REPLACEMENT_RELATIONSHIPS),
                        sa.func.coalesce(cr.c.invalid_reason, "") == "",
                    )
                    .order_by(cr.c.concept_id_1, cr.c.relationship_id, target.c.concept_id)
                )
                for row in rows:
                    found[row.concept_id_1].append(
                        Replacement(
                            relationship_id=row.relationship_id,
                            concept_id=row.concept_id,
                            concept_name=row.concept_name,
                            standard_concept=_flag(row.standard_concept),
                        )
                    )
        return found

    def vocabulary_version(self) -> str | None:
        with self._engine.connect() as conn:
            return conn.execute(
                sa.select(vocabulary.c.vocabulary_version).where(
                    vocabulary.c.vocabulary_id == "None"
                )
            ).scalar_one_or_none()


def open_vocabulary_engine(database: str | None = None) -> tuple[sa.Engine, str]:
    """Return ``(vocab_engine, description)`` for the local vocabulary.

    Resolves the stack config's CDM database the way omop-constructs does:
    ``[tools.omop_semantics].cdm_db`` (default ``"cdm_db"``), or ``database``
    when given, including a vocabulary on its own database. Without a readable
    stack config, ``ENGINE_CDM`` or ``ENGINE`` may give a SQLAlchemy URL whose
    vocabulary tables are in the default schema.

    The engine never registers schema claims, so the audit writes nothing.
    """
    try:
        stack = load_stack_config()
    except (FileNotFoundError, ValueError):
        env_name = next((name for name in ("ENGINE_CDM", "ENGINE") if os.getenv(name)), None)
        if database is None and env_name is not None:
            engine = sa.create_engine(os.environ[env_name]).execution_options(
                schema_translate_map={Role.PRIMARY.value: None, Role.VOCAB.value: None}
            )
            return engine, f"${env_name} (default schema)"
        raise
    resolver = Resolver(stack)
    name = database or resolver.resolve_package_config(OmopSemanticsConfig).cdm_db
    resolved = resolver.resolve_database(name)
    if not isinstance(resolved, ResolvedCDMDatabase):
        raise ConfigurationError(f"database entry {name!r} is not a CDM database")
    _primary, vocab = resolved.create_engines(register_claims=False)
    return vocab, f"stack config database {name!r} (vocab schema {resolved.vocab_schema!r})"


__all__ = ["REPLACEMENT_RELATIONSHIPS", "SqlConceptLookup", "open_vocabulary_engine"]
