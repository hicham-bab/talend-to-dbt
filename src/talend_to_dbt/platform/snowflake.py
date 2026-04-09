"""Snowflake platform adapter."""

from __future__ import annotations

from .adapter import PlatformAdapter


_TYPE_MAP = {
    "string": "VARCHAR",
    "integer": "INTEGER",
    "bigint": "BIGINT",
    "float": "FLOAT",
    "double": "DOUBLE",
    "boolean": "BOOLEAN",
    "date": "DATE",
    "decimal": "NUMBER(18,2)",
    "tinyint": "SMALLINT",
    "smallint": "SMALLINT",
    "char": "VARCHAR(1)",
    "binary": "BINARY",
}


class SnowflakeAdapter(PlatformAdapter):
    def map_data_type(self, talend_type: str, length=None, precision=None) -> str:
        generic = self.talend_to_generic(talend_type)
        result = _TYPE_MAP.get(generic, "VARCHAR")
        if generic == "decimal" and precision:
            result = f"NUMBER({length or 18},{precision})"
        if generic == "string" and length:
            result = f"VARCHAR({length})"
        return result

    def profiles_yml(self) -> str:
        c = self.config
        account = c.host or '{{ env_var("DBT_SNOWFLAKE_ACCOUNT") }}'
        user = c.user or '{{ env_var("DBT_SNOWFLAKE_USER") }}'
        password = '{{ env_var("DBT_SNOWFLAKE_PASSWORD") }}'
        database = c.database or '{{ env_var("DBT_SNOWFLAKE_DATABASE") }}'
        warehouse = c.warehouse or '{{ env_var("DBT_SNOWFLAKE_WAREHOUSE") }}'
        role = c.user or "TRANSFORMER"
        project_name = c.database or "my_project"
        return (
            f"{project_name}:\n"
            f"  outputs:\n"
            f"    dev:\n"
            f"      type: snowflake\n"
            f"      account: {account}\n"
            f"      user: {user}\n"
            f"      password: '{password}'\n"
            f"      role: {role}\n"
            f"      database: {database}\n"
            f"      warehouse: {warehouse}\n"
            f"      schema: {c.schema_name or 'PUBLIC'}\n"
            f"      threads: {c.threads}\n"
            f"  target: dev\n"
        )

    def dbt_project_config(self) -> dict:
        return {"require-dbt-version": [">=1.7.0"]}

    def adapter_name(self) -> str:
        return "dbt-snowflake"
