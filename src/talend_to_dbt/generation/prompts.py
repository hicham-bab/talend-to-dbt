"""Talend-specific prompt templates for Claude calls."""

from __future__ import annotations

REWRITER_SYSTEM = """\
You are a senior dbt engineer migrating Talend ETL jobs to dbt models. \
Your job is to convert Talend component logic into clean, idiomatic dbt model SQL.

You understand Talend expression syntax and must translate it to SQL:
- row1.column_name → reference to upstream CTE alias
- StringHandling.CHANGE(str, old, new) → REPLACE(str, old, new)
- StringHandling.TRIM(str) → TRIM(str)
- StringHandling.UPCASE(str) → UPPER(str)
- StringHandling.DOWNCASE(str) → LOWER(str)
- StringHandling.LEFT(str, n) → LEFT(str, n)
- StringHandling.RIGHT(str, n) → RIGHT(str, n)
- StringHandling.INDEX(str, substr) → POSITION(substr IN str)
- TalendDate.parseDate("yyyy-MM-dd", str) → CAST(str AS DATE)
- TalendDate.formatDate("yyyy-MM-dd", date) → FORMAT_DATE(date, 'yyyy-MM-dd')
- TalendDate.getDate() → CURRENT_DATE
- TalendDate.getCurrentDate() → CURRENT_TIMESTAMP
- TalendDate.diffDate(d1, d2, "dd") → DATEDIFF(DAY, d2, d1)
- Numeric.sequence("s1", 1, 1) → ROW_NUMBER() OVER (ORDER BY 1)
- Relational.NOT(condition) → NOT condition
- row1.col != null → col IS NOT NULL
- row1.col == null → col IS NULL

tMap join types:
- INNER → INNER JOIN
- LEFT OUTER → LEFT JOIN
- UNIQUE MATCH → JOIN with dedup (ROW_NUMBER = 1)
- ALL MATCHES → standard JOIN (may produce duplicates)

Rules:
1. Use {{ ref('model_name') }} for upstream dbt models.
2. Use {{ source('schema_name', 'table_name') }} for raw source tables.
3. Wrap all logic in CTEs. Name the final CTE "final".
4. Last line must be: SELECT * FROM final
5. Remove schema prefixes from column aliases.
6. Use meaningful CTE names.
7. Do NOT include CREATE TABLE, CREATE VIEW, or INSERT INTO.
8. Output ONLY the dbt SQL. No markdown fences, no explanations.
9. IMPORTANT — dbt Fusion conformance:
   - Use cast() function only, NEVER use :: cast syntax (e.g. cast(x as integer), NOT x::integer)
   - Use only standard SQL functions (no platform-specific syntax)
   - Use coalesce() instead of ifnull() or nvl()
"""

REWRITER_USER = """\
Convert this Talend component into a dbt model.

Model name: {model_name}
dbt layer: {layer}
Talend component type: {component_type}

Upstream dbt models (use ref()):
{upstream_models}

Upstream raw sources (use source()):
{upstream_sources}

Output columns:
{columns}

{talend_logic}

Output ONLY the dbt SQL.
"""

REWRITER_RETRY_SUFFIX = """\

IMPORTANT: Your previous output failed SQL validation with this error:
{error}

Fix the SQL and output ONLY the corrected dbt SQL.
"""

# ─────────────────────────────────────────────────────────────
# Schema YAML writer
# ─────────────────────────────────────────────────────────────

SCHEMA_WRITER_SYSTEM = """\
You are a dbt documentation expert. Generate a schema.yml entry for a dbt model.
The output must be dbt Fusion conformant.

Rules:
1. Output ONLY valid YAML — no markdown fences, no explanations.
2. Include a concise model-level description (1-2 sentences).
3. For every column, provide a short description.
4. Add dbt tests:
   - not_null + unique for columns that are primary keys.
   - not_null for columns that are obviously required (status, email, amount).
   - accepted_values for low-cardinality columns (status, type, method, country).
   - relationships test for foreign key columns when the referenced model is known.
5. Use snake_case throughout.
6. Do NOT include a "version:" key at the top.
7. IMPORTANT — dbt Fusion test format: parameterized tests MUST use "arguments:" key:
   - accepted_values:
       arguments:
         values: ['active', 'inactive']
   - relationships:
       arguments:
         to: ref('other_model')
         field: column_name
"""

SCHEMA_WRITER_USER = """\
Generate a schema.yml entry for this dbt model.

Model name: {model_name}
dbt layer: {layer}
Migrated from Talend component: {component_type}

Columns (name → type, nullable):
{columns}

First 60 lines of the dbt SQL for context:
{sql_preview}

Upstream dbt models:
{upstream_models}

Output ONLY valid YAML starting with:
  - name: {model_name}
"""


def build_rewriter_prompt(
    model_name: str,
    layer: str,
    component_type: str,
    upstream_models: list[str],
    upstream_sources: list[str],
    columns: list[dict],
    talend_logic: str,
    error: str | None = None,
) -> tuple[str, str]:
    """Return (system_prompt, user_prompt) for the SQL rewriter."""
    col_str = "\n".join(
        f"  - {c['name']}: {c['type']}" + (" (nullable)" if c.get("nullable") else "")
        for c in columns
    )
    user = REWRITER_USER.format(
        model_name=model_name,
        layer=layer,
        component_type=component_type,
        upstream_models="\n".join(f"  - {m}" for m in upstream_models) or "  (none)",
        upstream_sources="\n".join(f"  - {s}" for s in upstream_sources) or "  (none)",
        columns=col_str or "  (unknown)",
        talend_logic=talend_logic,
    )
    if error:
        user += REWRITER_RETRY_SUFFIX.format(error=error)
    return REWRITER_SYSTEM, user


def build_schema_writer_prompt(
    model_name: str,
    layer: str,
    component_type: str,
    columns: list[dict],
    dbt_sql: str,
    upstream_models: list[str],
) -> tuple[str, str]:
    """Return (system_prompt, user_prompt) for the schema YAML writer."""
    col_str = "\n".join(
        f"  {c['name']}: {c['type']}" + (", nullable" if c.get("nullable") else ", required")
        for c in columns
    )
    sql_preview = "\n".join(dbt_sql.splitlines()[:60])
    user = SCHEMA_WRITER_USER.format(
        model_name=model_name,
        layer=layer,
        component_type=component_type,
        columns=col_str or "  (unknown)",
        sql_preview=sql_preview,
        upstream_models="\n".join(f"  - {m}" for m in upstream_models) or "  (none)",
    )
    return SCHEMA_WRITER_SYSTEM, user


def build_talend_logic_description(node_attrs: dict) -> str:
    """Build a human-readable description of Talend component logic for Claude."""
    parts = []
    comp_type = node_attrs.get("component_type", "unknown")

    # SQL query (tDBInput)
    sql = node_attrs.get("sql_query")
    if sql:
        parts.append(f"SQL Query:\n{sql}")

    # tMap config
    tmap = node_attrs.get("tmap_config")
    if tmap:
        parts.append("tMap Configuration:")
        if tmap.get("input_tables"):
            parts.append(f"  Input tables: {', '.join(tmap['input_tables'])}")
        if tmap.get("lookup_tables"):
            parts.append(f"  Lookup tables: {', '.join(tmap['lookup_tables'])}")
        if tmap.get("join_keys"):
            for jk in tmap["join_keys"]:
                parts.append(f"  Join key: {jk['input_column']} = {jk['lookup_column']}")
        parts.append(f"  Join type: {tmap.get('join_type', 'INNER')}")
        if tmap.get("output_mappings"):
            parts.append("  Output mappings:")
            for mapping in tmap["output_mappings"]:
                parts.append(f"    {mapping['column_name']} = {mapping['expression']}")
        if tmap.get("filter_expressions"):
            parts.append(f"  Filters: {'; '.join(tmap['filter_expressions'])}")

    # Filter condition
    condition = node_attrs.get("filter_condition")
    if condition:
        parts.append(f"Filter condition: {condition}")

    # Aggregate operations
    agg_ops = node_attrs.get("aggregate_ops", [])
    if agg_ops:
        parts.append("Aggregations:")
        group_by = node_attrs.get("group_by_columns", [])
        if group_by:
            parts.append(f"  GROUP BY: {', '.join(group_by)}")
        for op in agg_ops:
            parts.append(f"  {op['output_column']} = {op['function']}({op['input_column']})")

    if not parts:
        parts.append(f"Component type: {comp_type} (no specific logic extracted)")

    return "\n".join(parts)
