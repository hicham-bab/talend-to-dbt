"""BigQuery platform adapter."""

from __future__ import annotations

from .adapter import PlatformAdapter


_TYPE_MAP = {
    "string": "STRING",
    "integer": "INT64",
    "bigint": "INT64",
    "float": "FLOAT64",
    "double": "FLOAT64",
    "boolean": "BOOL",
    "date": "DATE",
    "decimal": "NUMERIC",
    "tinyint": "INT64",
    "smallint": "INT64",
    "char": "STRING",
    "binary": "BYTES",
}


class BigQueryAdapter(PlatformAdapter):
    def map_data_type(self, talend_type: str, length=None, precision=None) -> str:
        generic = self.talend_to_generic(talend_type)
        result = _TYPE_MAP.get(generic, "STRING")
        if generic == "decimal" and precision:
            result = f"NUMERIC({length or 18},{precision})"
        return result

    def profiles_yml(self) -> str:
        c = self.config
        project = c.project or '{{ env_var("DBT_BIGQUERY_PROJECT") }}'
        project_name = c.project or "my_project"
        return (
            f"{project_name}:\n"
            f"  outputs:\n"
            f"    dev:\n"
            f"      type: bigquery\n"
            f"      method: oauth\n"
            f"      project: {project}\n"
            f"      dataset: {c.schema_name or 'analytics'}\n"
            f"      threads: {c.threads}\n"
            f"      location: US\n"
            f"  target: dev\n"
        )

    def dbt_project_config(self) -> dict:
        return {"require-dbt-version": [">=1.7.0"]}

    def adapter_name(self) -> str:
        return "dbt-bigquery"
