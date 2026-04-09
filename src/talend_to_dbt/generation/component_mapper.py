"""Deterministic Talend component → dbt SQL template mapping."""

from __future__ import annotations

from ..extraction.models import TalendComponentType


def map_db_input(table_name: str, schema_name: str, sql_query: str | None) -> str:
    """tDBInput → source() reference or raw SQL."""
    if sql_query and sql_query.strip().upper().startswith("SELECT"):
        # Custom query — wrap it
        clean = sql_query.strip().rstrip(";")
        return (
            f"-- Source query from Talend tDBInput\n"
            f"-- Original: SELECT from {schema_name}.{table_name}\n\n"
            f"WITH source AS (\n"
            f"    {clean}\n"
            f"),\n\n"
            f"final AS (\n"
            f"    SELECT * FROM source\n"
            f")\n\n"
            f"SELECT * FROM final"
        )

    source_schema = schema_name or "raw"
    return (
        f"WITH source AS (\n"
        f"    SELECT * FROM {{{{ source('{source_schema}', '{table_name}') }}}}\n"
        f"),\n\n"
        f"final AS (\n"
        f"    SELECT * FROM source\n"
        f")\n\n"
        f"SELECT * FROM final"
    )


def map_tmap(
    upstream_refs: dict[str, str],
    output_mappings: list[dict],
    join_keys: list[dict],
    join_type: str,
    filter_expressions: list[str],
    columns: list[dict],
) -> str:
    """tMap → full SQL with column mappings, joins, and filters.

    upstream_refs: {table_name: dbt_ref_expression}
    output_mappings: [{column_name, expression, type}]
    join_keys: [{input_column, lookup_column}]
    """
    import re

    # Determine if this is a join or single-source transformation
    ref_names = list(upstream_refs.keys())
    ref_exprs = list(upstream_refs.values())

    if not ref_exprs:
        return map_generic_passthrough("{{ source('raw', 'TODO') }}", "tMap with no upstream")

    # Build CTE declarations for each upstream
    cte_parts = []
    cte_aliases = {}
    for i, (name, ref_expr) in enumerate(upstream_refs.items()):
        # Clean alias name
        alias = re.sub(r"[^a-z0-9_]", "_", name.lower()).strip("_") if name else f"source_{i+1}"
        cte_aliases[name] = alias
        cte_parts.append(f"{alias} AS (\n    SELECT * FROM {ref_expr}\n)")

    ctes = ",\n\n".join(cte_parts)

    # Build SELECT column list from output mappings
    if output_mappings:
        select_parts = []
        for mapping in output_mappings:
            col_name = mapping.get("column_name", "")
            expression = mapping.get("expression", "")
            if not col_name:
                continue

            # Translate Talend expression to SQL
            sql_expr = _translate_tmap_expression(expression, cte_aliases)

            if sql_expr == col_name or not sql_expr:
                select_parts.append(f"        {col_name}")
            else:
                select_parts.append(f"        {sql_expr} AS {col_name}")

        select_str = ",\n".join(select_parts) if select_parts else "        *"
    else:
        select_str = "        *"

    # Build FROM + JOIN clause
    first_alias = list(cte_aliases.values())[0] if cte_aliases else "source"

    if len(cte_aliases) > 1 and join_keys:
        # Join query
        other_aliases = list(cte_aliases.values())[1:]
        jt = join_type.upper().replace("_", " ")
        if "OUTER" in jt:
            jt = "LEFT JOIN"
        elif "INNER" in jt or jt == "":
            jt = "INNER JOIN"
        else:
            jt = "LEFT JOIN"

        on_clauses = []
        for jk in join_keys:
            input_col = _translate_tmap_expression(jk.get("input_column", ""), cte_aliases)
            lookup_col = jk.get("lookup_column", "")
            lookup_alias = other_aliases[0] if other_aliases else "lookup"
            on_clauses.append(f"{input_col} = {lookup_alias}.{lookup_col}")

        on_str = "\n            AND ".join(on_clauses) if on_clauses else "1 = 1  -- TODO: join keys"

        join_str = f"    FROM {first_alias}\n"
        for other in other_aliases:
            join_str += f"    {jt} {other}\n        ON {on_str}\n"
    else:
        join_str = f"    FROM {first_alias}\n"

    # Build WHERE clause from filter expressions
    where_str = ""
    if filter_expressions:
        conditions = []
        for expr in filter_expressions:
            translated = _translate_tmap_expression(expr, cte_aliases)
            if translated:
                conditions.append(translated)
        if conditions:
            where_str = "    WHERE " + " AND ".join(conditions) + "\n"

    return (
        f"WITH {ctes},\n\n"
        f"final AS (\n"
        f"    SELECT\n"
        f"{select_str}\n"
        f"{join_str}"
        f"{where_str}"
        f")\n\n"
        f"SELECT * FROM final"
    )


def _translate_tmap_expression(expression: str, cte_aliases: dict[str, str]) -> str:
    """Translate a Talend tMap expression to SQL."""
    import re

    if not expression:
        return ""

    result = expression

    # Replace row references: row1.col → alias.col or just col
    # Map input table names to CTE aliases
    for table_name, alias in cte_aliases.items():
        # Replace table_name.column → alias.column
        result = result.replace(f"{table_name}.", f"{alias}.")

    # Replace row1.col, row2.col etc with just the column name (if single source)
    if len(cte_aliases) <= 1:
        result = re.sub(r"row\d+\.", "", result)
    else:
        # Map row1 → first alias, row2 → second alias, etc.
        aliases = list(cte_aliases.values())
        for i, alias in enumerate(aliases):
            result = result.replace(f"row{i+1}.", f"{alias}.")
        # Fallback: any remaining row references
        result = re.sub(r"row\d+\.", f"{aliases[0]}." if aliases else "", result)

    # Talend string functions → SQL
    result = re.sub(r'StringHandling\.TRIM\(([^)]+)\)', r'TRIM(\1)', result)
    result = re.sub(r'StringHandling\.UPCASE\(([^)]+)\)', r'UPPER(\1)', result)
    result = re.sub(r'StringHandling\.DOWNCASE\(([^)]+)\)', r'LOWER(\1)', result)
    result = re.sub(r'StringHandling\.LEFT\(([^,]+),\s*(\d+)\)', r'LEFT(\1, \2)', result)
    result = re.sub(r'StringHandling\.RIGHT\(([^,]+),\s*(\d+)\)', r'RIGHT(\1, \2)', result)
    result = re.sub(r'StringHandling\.CHANGE\(([^,]+),\s*([^,]+),\s*([^)]+)\)', r'REPLACE(\1, \2, \3)', result)
    result = re.sub(r'StringHandling\.INDEX\(([^,]+),\s*([^)]+)\)', r'POSITION(\2 IN \1)', result)

    # Talend date functions → SQL
    result = re.sub(r'TalendDate\.parseDate\([^,]+,\s*([^)]+)\)', r'CAST(\1 AS DATE)', result)
    result = re.sub(r'TalendDate\.getDate\(\)', 'CURRENT_DATE', result)
    result = re.sub(r'TalendDate\.getCurrentDate\(\)', 'CURRENT_TIMESTAMP', result)

    # Boolean comparisons
    result = result.replace('.equals("', " = '")
    result = result.replace('")', "'")
    result = result.replace('!= null', 'IS NOT NULL')
    result = result.replace('== null', 'IS NULL')
    result = result.replace('!=null', 'IS NOT NULL')
    result = result.replace('==null', 'IS NULL')

    # String concatenation: + → ||
    # Only replace + that's between string expressions (heuristic: between quotes or identifiers)
    result = re.sub(r'"\s*\+\s*"', "' || '", result)
    result = re.sub(r'"\s*\+\s*', "' || ", result)
    result = re.sub(r'\s*\+\s*"', " || '", result)

    # Remaining Java-style + for string concatenation → SQL ||
    # Be careful not to replace arithmetic +
    # Heuristic: if it involves function calls or column refs, use ||
    if "TRIM(" in result or "UPPER(" in result or "LOWER(" in result:
        result = result.replace(" + ", " || ")

    # Clean up HTML entities from XML
    result = result.replace("&quot;", "'")
    result = result.replace("&amp;", "&")
    result = result.replace("&lt;", "<")
    result = result.replace("&gt;", ">")

    return result


def map_filter_row(
    upstream_ref: str,
    condition: str,
    columns: list[dict],
) -> str:
    """tFilterRow → WHERE clause."""
    translated = _translate_talend_condition(condition)
    col_list = _build_select_list(columns)

    return (
        f"WITH source AS (\n"
        f"    SELECT * FROM {upstream_ref}\n"
        f"),\n\n"
        f"final AS (\n"
        f"    SELECT\n"
        f"        {col_list}\n"
        f"    FROM source\n"
        f"    WHERE {translated}\n"
        f")\n\n"
        f"SELECT * FROM final"
    )


def map_aggregate_row(
    upstream_ref: str,
    group_by_columns: list[str],
    aggregate_ops: list[dict],
    columns: list[dict],
) -> str:
    """tAggregateRow → GROUP BY + aggregate functions."""
    group_cols = ", ".join(group_by_columns) if group_by_columns else "1"

    select_parts = list(group_by_columns)
    for op in aggregate_ops:
        func = op.get("function", "COUNT").upper()
        input_col = op.get("input_column", "*")
        output_col = op.get("output_column", f"{func.lower()}_{input_col}")
        select_parts.append(f"{func}({input_col}) AS {output_col}")

    if not select_parts:
        select_parts = ["*"]

    select_str = ",\n        ".join(select_parts)

    return (
        f"WITH source AS (\n"
        f"    SELECT * FROM {upstream_ref}\n"
        f"),\n\n"
        f"final AS (\n"
        f"    SELECT\n"
        f"        {select_str}\n"
        f"    FROM source\n"
        f"    GROUP BY {group_cols}\n"
        f")\n\n"
        f"SELECT * FROM final"
    )


def map_uniq_row(
    upstream_ref: str,
    unique_keys: list[str],
    columns: list[dict],
) -> str:
    """tUniqRow → deduplication with ROW_NUMBER."""
    col_list = _build_select_list(columns)
    partition_cols = ", ".join(unique_keys) if unique_keys else "1"

    return (
        f"WITH source AS (\n"
        f"    SELECT * FROM {upstream_ref}\n"
        f"),\n\n"
        f"deduplicated AS (\n"
        f"    SELECT\n"
        f"        {col_list},\n"
        f"        ROW_NUMBER() OVER (PARTITION BY {partition_cols} ORDER BY 1) AS _row_num\n"
        f"    FROM source\n"
        f"),\n\n"
        f"final AS (\n"
        f"    SELECT\n"
        f"        {col_list}\n"
        f"    FROM deduplicated\n"
        f"    WHERE _row_num = 1\n"
        f")\n\n"
        f"SELECT * FROM final"
    )


def map_join(
    main_ref: str,
    lookup_ref: str,
    join_keys: list[dict],
    join_type: str,
    columns: list[dict],
) -> str:
    """tJoin → SQL JOIN."""
    jt = join_type.upper().replace("_", " ")
    if jt not in ("INNER JOIN", "LEFT JOIN", "LEFT OUTER JOIN", "RIGHT JOIN", "FULL OUTER JOIN"):
        jt = "LEFT JOIN"
    if jt == "LEFT OUTER JOIN":
        jt = "LEFT JOIN"

    on_clauses = []
    for jk in join_keys:
        on_clauses.append(f"main.{jk['input_column']} = lookup.{jk['lookup_column']}")
    on_str = " AND ".join(on_clauses) if on_clauses else "1 = 1  -- TODO: specify join keys"

    return (
        f"WITH main AS (\n"
        f"    SELECT * FROM {main_ref}\n"
        f"),\n\n"
        f"lookup AS (\n"
        f"    SELECT * FROM {lookup_ref}\n"
        f"),\n\n"
        f"final AS (\n"
        f"    SELECT\n"
        f"        main.*\n"
        f"    FROM main\n"
        f"    {jt} lookup\n"
        f"        ON {on_str}\n"
        f")\n\n"
        f"SELECT * FROM final"
    )


def map_unite(upstream_refs: list[str]) -> str:
    """tUnite → UNION ALL."""
    if not upstream_refs:
        return "-- TODO: no upstream references for tUnite\nSELECT 1"

    parts = []
    for i, ref in enumerate(upstream_refs):
        alias = f"source_{i + 1}"
        parts.append(f"SELECT * FROM {ref}")

    union_sql = "\n\nUNION ALL\n\n".join(parts)

    return (
        f"WITH unioned AS (\n"
        f"    {union_sql}\n"
        f"),\n\n"
        f"final AS (\n"
        f"    SELECT * FROM unioned\n"
        f")\n\n"
        f"SELECT * FROM final"
    )


def map_generic_passthrough(upstream_ref: str, comment: str = "") -> str:
    """Generic passthrough for components with no transformation logic."""
    header = f"-- {comment}\n\n" if comment else ""
    return (
        f"{header}"
        f"WITH source AS (\n"
        f"    SELECT * FROM {upstream_ref}\n"
        f"),\n\n"
        f"final AS (\n"
        f"    SELECT * FROM source\n"
        f")\n\n"
        f"SELECT * FROM final"
    )


def _translate_talend_condition(condition: str) -> str:
    """Best-effort translation of Talend filter expressions to SQL WHERE."""
    import re

    if not condition:
        return "TRUE  -- TODO: translate Talend filter condition"

    result = condition

    # Clean HTML entities first
    result = result.replace("&quot;", '"')
    result = result.replace("&amp;", "&")
    result = result.replace("&lt;", "<")
    result = result.replace("&gt;", ">")

    # Remove Java-style row references: row1.column → column
    result = re.sub(r"row\d+\.", "", result)

    # Translate .equals("value") → = 'value'
    result = re.sub(r'\.equals\(\s*"([^"]*)"\s*\)', r" = '\1'", result)
    result = re.sub(r"\.equals\(\s*'([^']*)'\s*\)", r" = '\1'", result)

    # Translate .compareTo("value") == 0 → = 'value'
    result = re.sub(r'\.compareTo\(\s*"([^"]*)"\s*\)\s*==\s*0', r" = '\1'", result)

    # Null checks
    result = re.sub(r"!=\s*null", "IS NOT NULL", result)
    result = re.sub(r"==\s*null", "IS NULL", result)

    # Boolean operators
    result = result.replace("&&", " AND ")
    result = result.replace("||", " OR ")

    # Negation (careful: don't break != or SQL NOT)
    result = re.sub(r"(?<!=)!(?!=)", "NOT ", result)

    # Java string quotes → SQL single quotes
    result = result.replace('"', "'")

    return result.strip()


def _build_select_list(columns: list[dict]) -> str:
    """Build a SELECT column list from column metadata."""
    if not columns:
        return "*"
    col_names = [c.get("name", "") for c in columns if c.get("name")]
    if not col_names:
        return "*"
    return ",\n        ".join(col_names)
