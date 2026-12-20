"""oa-configurator config for omop-semantics.

Only the concept audit (``omop-semantics audit-concepts``) reads a database, so
this module is imported only when the ``audit`` extra is installed.
"""

from __future__ import annotations

from typing import Annotated, ClassVar

from oa_configurator import CDMDatabaseConfig, PackageConfigBase, RefTo


class OmopSemanticsConfig(PackageConfigBase):
    """The ``[tools.omop_semantics]`` section of the stack config.

    ``cdm_db`` defaults to ``"cdm_db"``, the same database entry omop-alchemy
    and omop-constructs use, so the audit checks the vocabulary they load.
    """

    tool_name: ClassVar[str] = "omop_semantics"

    cdm_db: Annotated[str, RefTo(CDMDatabaseConfig)] = "cdm_db"


__all__ = ["OmopSemanticsConfig"]
