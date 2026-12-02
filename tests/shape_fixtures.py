from pathlib import Path

from ruamel.yaml import YAML


def write_shapes(directory: Path, *shapes) -> Path:
    path = directory / "site.yaml"
    YAML(typ="safe").dump({"shapes": list(shapes)}, path)
    return path
