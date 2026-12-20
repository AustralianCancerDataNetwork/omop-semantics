# Internals

## Package layout

```
src/omop_semantics/
├── __init__.py              # Package root: UNKNOWN, path helpers
├── unknowns.py              # Loader for the behavioural fallback catalogue
├── base.py                  # ConceptEnum base class
├── links.py                 # CDM event-field link mechanisms
├── profiles.py              # CDM profile runtime and row fragments
├── cdm_domains.py           # Concept-column domain rules from the CDM 5.4 spec
├── projection/              # Semantic projection: shapes, bindings, results
├── utils/
│   └── paths.py             # BASE_DIR, SCHEMA_DIR, INSTANCE_DIR
├── runtime/
│   ├── __init__.py          # Public runtime exports
│   ├── default_valuesets.py # Eagerly loaded default runtime object
│   ├── value_sets.py        # RuntimeValueSets hierarchy and compiler
│   ├── resolver.py          # OmopSemanticEngine, OmopRegistryRuntime, resolver
│   ├── instance_loader.py   # YAML loading and profile interpolation helpers
│   └── renderers.py         # HTML rendering helpers for notebooks
└── schema/
    ├── imports.py          # Installed schema paths and LinkML import map
    ├── codegen.py           # PydanticGenerator wrapper and CLI
    ├── dump.py              # YAML dump utility
    ├── configuration/
    │   └── core/omop_unknowns.yaml # Fallback catalogue schema
    ├── instances/
    │   └── unknowns.yaml     # Behavioural fallback data
    └── generated_models/
        ├── omop_unknowns.py  # Generated catalogue model
        └── ...               # Other committed Pydantic models
```

## Public surfaces

### Package root

```python
from omop_semantics import UNKNOWN, UnknownValue, UnknownReason
from omop_semantics import BASE_DIR, SCHEMA_DIR, INSTANCE_DIR
```

`BASE_DIR` points to the installed `omop_semantics` package. `SCHEMA_DIR` and `INSTANCE_DIR` point to its `configuration/` and `instances/` subdirectories. LinkML consumers can use `omop_semantics.schema.schema_path()` and `importmap()` to resolve shipped schemas without network access.

### Value-set runtime

```python
from omop_semantics.runtime.default_valuesets import runtime
```

`default_valuesets` loads and compiles the full value-set registry eagerly at import time. If the YAML files are missing or malformed, the error surfaces at import.

The object hierarchy is:

```
RuntimeValueSets          ← runtime
  └── RuntimeValueSet     ← runtime.staging
        └── RuntimeSemanticUnit   ← runtime.staging.t_stage_concepts
              ├── RuntimeEnum     ← wraps OmopEnum
              ├── RuntimeGroup    ← wraps OmopGroup
              └── OmopConcept     ← exact singleton
```

Access is scoped to each level: `runtime.staging.t_stage_concepts.t3` returns a concept id, but `runtime.staging.t3` raises `AttributeError`. `RuntimeValueSet` and `RuntimeSemanticUnit` implement `__dir__`, so tab-completion lists the names available at each level. See [Value Sets](valuesets.md#object-hierarchy).

### Template/profile runtime

```python
from omop_semantics.runtime import OmopSemanticEngine
```

`OmopSemanticEngine` wires together:

- `OmopSemanticResolver` — resolves `OmopConcept / OmopGroup / OmopEnum / OmopValueSet` → `set[int]`
- `OmopTemplateRuntime` — compiles a single `OmopTemplate` into a `CompiledTemplate`
- `OmopRegistryRuntime` — indexed access to compiled templates with caching
- `SemanticProfileRuntime` — optional symbolic view of profile objects for inspection and documentation

### Lower-level helpers

```python
from omop_semantics.runtime import (
    load_registry_fragment,
    merge_registry_fragments,
    load_symbol_module,
)
```

These are exposed for cases where you want to assemble registry fragments manually. They are also used internally by `from_yaml_paths()`.

## What `from_yaml_paths()` does

1. Loads the CDM profile catalogue from `profiles.yaml` (or the custom `profiles_path` if provided).
2. For each registry file, checks whether any template uses a string-named `cdm_profile`. If so, expands those names against the catalogue, then validates the result as a `RegistryFragment`. Files with fully-expanded profiles are loaded directly.
3. Merges all fragments into a single `RegistryFragment`.
4. Loads any `profile_paths` files as raw symbol dictionaries (no schema validation) and stores them in `SemanticProfileRuntime`.

## Compilation and caching

`OmopRegistryRuntime` compiles templates on first access and caches the result, so later calls to `get()`, `by_role()`, `compile_all()` and similar methods reuse it.

To compile explicitly:

```python
engine.registry_runtime.compile_index()
```

## Registry diff and merge

Two `OmopRegistryRuntime` instances can be compared:

```python
diff = engine_a.registry_runtime.diff(engine_b.registry_runtime)
diff.added_templates    # templates in b but not a
diff.removed_templates  # templates in a but not b
diff.changed_templates  # templates in both but with different compiled output
diff.is_empty           # True if the registries are semantically identical
```

They can also be merged:

```python
merged = engine_a.registry_runtime.merge(
    engine_b.registry_runtime,
    strategy="prefer_other",  # or "prefer_self" (default) or "error"
)
```

The merged result flattens both registries into a single group. Original group structure is not preserved.

## CLI

`omop-semantics gen-models` regenerates the committed Pydantic models from the LinkML schemas (see [Regenerating the Pydantic models](schema-and-instances.md#regenerating-the-pydantic-models)). It wraps LinkML's `PydanticGenerator`, with options pinned in `schema/codegen.py`.

`omop-semantics importmap` writes the LinkML import map for the installed schemas (see [LinkML generators](importing-schemas.md#linkml-generators)).

## Notebook rendering

The main runtime types implement `_repr_html_` for notebook display.
