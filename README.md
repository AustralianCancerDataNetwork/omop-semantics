# omop-semantics

**omop-semantics** is a Python library for defining and managing **semantic conventions on top of OMOP CDM**.

It gives you a structured, versioned, portable layer for describing which OMOP concepts are valid in a given context, how they map to CDM row shapes, and what fallback concepts to use when a mapping cannot be completed. Conventions are authored in YAML, validated against schemas, and exposed as typed Python objects — not scattered across ETL code, SQL, or documentation.

---

## Runtime contract owners

| Contract | Public API | Stability |
| --- | --- | --- |
| Named concepts and value sets | `omop_semantics.runtime.default_valuesets.runtime` | stable |
| Value-set runtime classes and the concept-set rule | `omop_semantics.runtime.value_sets` ([contract](docs/valuesets.md#concept-set-contract)) | stable |
| Compiled semantic templates and CDM profiles | `omop_semantics.runtime.OmopSemanticEngine` | stable |
| Fallback concepts and reason codes | `omop_semantics.unknowns` | stable |
| CDM event-field links | `omop_semantics.links` exports `LINK_MECHANISMS`, `LinkMechanism`, and `field_concept_id` | stable |
| YAML shapes, source bindings, projection results, and vocabulary checks | `omop_semantics.projection` | **provisional** ([why](docs/projection.md#stability)) |

"Stable" follows semantic versioning from 1.0: breaking changes need a major
release. Shipped concept IDs are corrected when they are wrong or non-standard;
a correction that changes an ID is released as breaking.

Optional extra: `codegen` (regenerating the committed models from a source
checkout). The concept audit is a repository script built on omop-alchemy:
see [Concept Audit](docs/usage/concept-audit.md).

---

## Key properties

- **Portable** — no database or vocabulary graph required
- **Versionable** — conventions are tracked in git alongside code
- **Extensible** — add project-specific definitions on top of the shipped ones
- **Integrates with pipelines** — drives ETL logic, validation, and documentation from a single source

---

## When to use this

Use **omop-semantics** if you:

- have project-specific rules about which OMOP concepts are valid,
- need consistent concept groupings across ETL and analytics,
- want semantic conventions to be explicit, testable, and versioned,
- are working in domains like oncology where OMOP alone is too permissive.

---

## Docs

- [Usage](docs/usage.md) — loading paths and code patterns
- [Data Model](docs/data-model.md) — profiles, templates, and semantic objects
- [Schema & Instances](docs/schema-and-instances.md) — authoring assets and file organisation
- [Semantic Projection](docs/projection.md) — authoring shapes and projecting records
- [Fallback Concepts](docs/unknowns.md) — the shipped unknown and default concepts
- [Concept Audit](docs/usage/concept-audit.md) — check the bundled concepts against your local vocabulary
- [Internals](docs/internals.md) — package structure and load-time behaviour
