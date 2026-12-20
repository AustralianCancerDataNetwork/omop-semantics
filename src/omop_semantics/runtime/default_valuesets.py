"""The default value-set runtime compiled from the shipped YAML.

``runtime`` is the only public name in this module; everything else is a
private build step.
"""

from linkml_runtime.loaders import yaml_loader

from omop_semantics.runtime.value_sets import (
    compile_valuesets,
    index_semantic_units,
    interpolate_valuesets,
)
from omop_semantics.schema.generated_models.omop_named_sets import CDMSemanticUnits
from omop_semantics.utils.paths import INSTANCE_DIR

__all__ = ["runtime"]

_enumerators = yaml_loader.load(
    str(INSTANCE_DIR / "enumerators.yaml"),
    target_class=CDMSemanticUnits,
)
_index = index_semantic_units(_enumerators)  # type: ignore
_raw_value_sets = yaml_loader.load_as_dict(str(INSTANCE_DIR / "valuesets.yaml"))
_value_set_objects = interpolate_valuesets(_raw_value_sets, _index)  # type: ignore
runtime = compile_valuesets(_value_set_objects)
