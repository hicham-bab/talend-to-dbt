"""Redshift platform adapter."""

from __future__ import annotations

from .adapter import PlatformAdapter


_TYPE_MAP = {
    "string": "VARCHAR(256)",
    "integer": "INTEGER",
    "bigint": "BIGINT",
    "float": "REAL",
    "double": "DOUBLE PRECISION",
    "boolean": "BOOLEAN",
    "date": "DATE",
    "decimal": "DECIMAL(18,2)",
    "tinyint": "SMALLINT",
    "smallint": "SMALLINT",
    "char": "CHAR(1)",
    "binary": "VARCHAR(MAX)",
}


class RedshiftAdapter(PlatformAdapter):
    def map_data_type(self, talend_type: str, length=None, precision=None) -> str:
        generic = self.talend_to_generic(talend_type)
        result = _TYPE_MAP.get(generic, "VARCHAR(256)")
        if generic == "decimal" and precision:
            result = f"DECIMAL({length or 18},{precision})"
        if generic == "string" and length:
            result = f"VARCHAR({length})"
        return result

    def profiles_yml(self) -> str:
        c = self.config
        host = c.host or '{{ env_var("DBT_REDSHIFT_HOST") }}'
        user = c.user or '{{ env_var("DBT_REDSHIFT_USER") }}'
        password = '{{ env_var("DBT_REDSHIFT_PASSWORD") }}'
        dbname = c.database or '{{ env_var("DBT_REDSHIFT_DATABASE") }}'
        project_name = c.database or "my_project"
        return (
            f"{project_name}:\n"
            f"  outputs:\n"
            f"    dev:\n"
            f"      type: redshift\n"
            f"      host: {host}\n"
            f"      port: 5439\n"
            f"      user: {user}\n"
            f"      password: '{password}'\n"
            f"      dbname: {dbname}\n"
            f"      schema: {c.schema_name or 'public'}\n"
            f"      threads: {c.threads}\n"
            f"  target: dev\n"
        )

    def dbt_project_config(self) -> dict:
        return {"require-dbt-version": [">=1.7.0"]}

    def adapter_name(self) -> str:
        return "dbt-redshift"
