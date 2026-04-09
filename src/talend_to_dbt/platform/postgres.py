"""Postgres platform adapter (for development/testing)."""

from __future__ import annotations

from .adapter import PlatformAdapter


_TYPE_MAP = {
    "string": "VARCHAR",
    "integer": "INTEGER",
    "bigint": "BIGINT",
    "float": "REAL",
    "double": "DOUBLE PRECISION",
    "boolean": "BOOLEAN",
    "date": "DATE",
    "decimal": "NUMERIC(18,2)",
    "tinyint": "SMALLINT",
    "smallint": "SMALLINT",
    "char": "CHAR(1)",
    "binary": "BYTEA",
}


class PostgresAdapter(PlatformAdapter):
    def map_data_type(self, talend_type: str, length=None, precision=None) -> str:
        generic = self.talend_to_generic(talend_type)
        result = _TYPE_MAP.get(generic, "VARCHAR")
        if generic == "decimal" and precision:
            result = f"NUMERIC({length or 18},{precision})"
        if generic == "string" and length:
            result = f"VARCHAR({length})"
        return result

    def profiles_yml(self) -> str:
        c = self.config
        password = c.password or '{{ env_var("DBT_POSTGRES_PASSWORD") }}'
        project_name = c.database or "my_project"
        return (
            f"{project_name}:\n"
            f"  outputs:\n"
            f"    dev:\n"
            f"      type: postgres\n"
            f"      host: {c.host or 'localhost'}\n"
            f"      port: 5432\n"
            f"      user: {c.user or 'postgres'}\n"
            f"      password: '{password}'\n"
            f"      dbname: {c.database or 'analytics'}\n"
            f"      schema: {c.schema_name or 'public'}\n"
            f"      threads: {c.threads}\n"
            f"  target: dev\n"
        )

    def dbt_project_config(self) -> dict:
        return {"require-dbt-version": [">=1.7.0"]}

    def adapter_name(self) -> str:
        return "dbt-postgres"
