"""Extract and normalize Talend schemas for dbt column mapping."""

from __future__ import annotations

from .models import TalendColumnDef, TalendSchema, TalendComponent, TalendJob

# Talend type -> generic SQL type mapping
_TALEND_TYPE_MAP = {
    "id_String": "VARCHAR",
    "id_Integer": "INTEGER",
    "id_Long": "BIGINT",
    "id_Float": "FLOAT",
    "id_Double": "DOUBLE",
    "id_Boolean": "BOOLEAN",
    "id_Date": "DATE",
    "id_BigDecimal": "DECIMAL",
    "id_Byte": "TINYINT",
    "id_Short": "SMALLINT",
    "id_Character": "CHAR",
    "id_byte[]": "BINARY",
    "id_Object": "VARCHAR",
    "id_List": "VARCHAR",
    "id_Dynamic": "VARCHAR",
}


def talend_type_to_generic_sql(talend_type: str) -> str:
    """Convert a Talend type ID to a generic SQL type."""
    return _TALEND_TYPE_MAP.get(talend_type, "VARCHAR")


def get_output_columns(component: TalendComponent) -> list[dict]:
    """Get output column metadata from a component for dbt schema generation."""
    schema = component.output_schema
    if not schema:
        return []

    return [
        {
            "name": col.name,
            "type": talend_type_to_generic_sql(col.talend_type),
            "nullable": col.nullable,
            "is_pk": col.is_key,
            "is_fk": False,  # Talend doesn't explicitly mark FKs in schema
            "comment": col.comment,
        }
        for col in schema.columns
    ]


def merge_schemas(schemas: list[TalendSchema]) -> TalendSchema:
    """Merge multiple schemas into one (union of columns)."""
    seen = set()
    merged_cols = []
    for schema in schemas:
        for col in schema.columns:
            if col.name not in seen:
                seen.add(col.name)
                merged_cols.append(col)

    return TalendSchema(name="merged", columns=merged_cols)


def extract_source_schema(job: TalendJob) -> dict[str, TalendSchema]:
    """Extract schemas from source components in a job, keyed by table name."""
    result = {}
    for comp in job.source_components():
        table_name = comp.db_table or comp.unique_name
        if comp.output_schema:
            result[table_name] = comp.output_schema
    return result
