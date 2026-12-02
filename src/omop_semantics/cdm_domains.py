"""Concept-column domain requirements from the OMOP CDM 5.4 field specification."""

import json
from collections.abc import Mapping
from types import MappingProxyType

from omop_semantics.utils.paths import instance_resource


def _load_column_domains() -> Mapping[str, Mapping[str, tuple[str, ...]]]:
    data = json.loads(
        instance_resource("cdm_column_domains.json").read_text(encoding="utf-8")
    )
    return MappingProxyType(
        {
            table: MappingProxyType(
                {column: tuple(domains) for column, domains in columns.items()}
            )
            for table, columns in data.items()
        }
    )


CDM_COLUMN_DOMAINS = _load_column_domains()
