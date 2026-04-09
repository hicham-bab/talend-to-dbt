"""Databricks platform adapter."""

from __future__ import annotations

import re

from .adapter import PlatformAdapter
from .models import PlatformConfig


_TYPE_MAP = {
    "string": "STRING",
    "integer": "INT",
    "bigint": "BIGINT",
    "float": "FLOAT",
    "double": "DOUBLE",
    "boolean": "BOOLEAN",
    "date": "DATE",
    "decimal": "DECIMAL(18,2)",
    "tinyint": "TINYINT",
    "smallint": "SMALLINT",
    "char": "STRING",
    "binary": "BINARY",
}


class DatabricksAdapter(PlatformAdapter):
    def map_data_type(self, talend_type: str, length=None, precision=None) -> str:
        generic = self.talend_to_generic(talend_type)
        result = _TYPE_MAP.get(generic, "STRING")
        if generic == "decimal" and precision:
            result = f"DECIMAL({length or 18},{precision})"
        return result

    def profiles_yml(self) -> str:
        c = self.config
        host = c.host or '{{ env_var("DBT_DATABRICKS_HOST") }}'
        http_path = c.http_path or '{{ env_var("DBT_DATABRICKS_HTTP_PATH") }}'
        token = '{{ env_var("DBT_DATABRICKS_TOKEN") }}'
        project_name = c.catalog or "my_project"
        return (
            f"{project_name}:\n"
            f"  outputs:\n"
            f"    dev:\n"
            f"      type: databricks\n"
            f"      catalog: {c.catalog or 'main'}\n"
            f"      schema: {c.schema_name or 'default'}\n"
            f"      host: {host}\n"
            f"      http_path: {http_path}\n"
            f"      token: '{token}'\n"
            f"      threads: {c.threads}\n"
            f"  target: dev\n"
        )

    def dbt_project_config(self) -> dict:
        return {"require-dbt-version": [">=1.9.0"]}

    def adapter_name(self) -> str:
        return "dbt-databricks"

    def adapt_sql(self, sql: str) -> str:
        # Replace :: cast syntax with cast() function (Fusion compatibility)
        sql = re.sub(r"(\w+)::(\w+)", r"cast(\1 as \2)", sql)
        return sql

    def materialization_defaults(self) -> dict[str, str]:
        return {
            "staging": "view",
            "intermediate": "ephemeral",
            "marts": "table",
        }
