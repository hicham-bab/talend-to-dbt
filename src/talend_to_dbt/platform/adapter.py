"""Abstract platform adapter with factory."""

from __future__ import annotations

from abc import ABC, abstractmethod

from .models import DataPlatform, PlatformConfig


# Talend type → generic intermediate type
_TALEND_TO_GENERIC = {
    "id_String": "string",
    "id_Integer": "integer",
    "id_Long": "bigint",
    "id_Float": "float",
    "id_Double": "double",
    "id_Boolean": "boolean",
    "id_Date": "date",
    "id_BigDecimal": "decimal",
    "id_Byte": "tinyint",
    "id_Short": "smallint",
    "id_Character": "char",
    "id_byte[]": "binary",
    "id_Object": "string",
    "id_List": "string",
    "id_Dynamic": "string",
}


class PlatformAdapter(ABC):
    """Base class for platform-specific adaptation."""

    def __init__(self, config: PlatformConfig):
        self.config = config

    @abstractmethod
    def map_data_type(self, talend_type: str, length: int | None = None, precision: int | None = None) -> str:
        """Convert a Talend type to platform-specific SQL type."""
        ...

    @abstractmethod
    def profiles_yml(self) -> str:
        """Generate profiles.yml content for this platform."""
        ...

    @abstractmethod
    def dbt_project_config(self) -> dict:
        """Return platform-specific dbt_project.yml settings."""
        ...

    @abstractmethod
    def adapter_name(self) -> str:
        """Return the dbt adapter package name (e.g. 'dbt-databricks')."""
        ...

    def materialization_defaults(self) -> dict[str, str]:
        """Default materialization per layer."""
        return {
            "staging": "view",
            "intermediate": "ephemeral",
            "marts": "table",
        }

    def adapt_sql(self, sql: str) -> str:
        """Post-process generated SQL for Fusion + platform compatibility."""
        import re
        # Fusion conformance: replace :: cast syntax with cast() function
        sql = re.sub(r"(\w+)::(\w+)", r"cast(\1 as \2)", sql)
        return sql

    def talend_to_generic(self, talend_type: str) -> str:
        """Convert Talend type to generic intermediate type."""
        return _TALEND_TO_GENERIC.get(talend_type, "string")


def get_adapter(config: PlatformConfig) -> PlatformAdapter:
    """Factory: create the right adapter for the configured platform."""
    from .databricks import DatabricksAdapter
    from .snowflake import SnowflakeAdapter
    from .bigquery import BigQueryAdapter
    from .redshift import RedshiftAdapter
    from .postgres import PostgresAdapter

    adapters = {
        DataPlatform.DATABRICKS: DatabricksAdapter,
        DataPlatform.SNOWFLAKE: SnowflakeAdapter,
        DataPlatform.BIGQUERY: BigQueryAdapter,
        DataPlatform.REDSHIFT: RedshiftAdapter,
        DataPlatform.POSTGRES: PostgresAdapter,
    }
    cls = adapters.get(config.platform)
    if cls is None:
        raise ValueError(f"Unsupported platform: {config.platform}")
    return cls(config)
