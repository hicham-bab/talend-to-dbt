"""
Rule-based Talend → dbt model rewriter.
No Claude required. Produces correct but basic dbt SQL.
Fallback when no API key is available.
"""

from __future__ import annotations

from ..extraction.models import TalendComponentType
from .component_mapper import (
    map_aggregate_row,
    map_db_input,
    map_filter_row,
    map_generic_passthrough,
    map_join,
    map_tmap,
    map_uniq_row,
    map_unite,
)


def rewrite_to_dbt(context: dict) -> str:
    """Convert Talend component context to dbt SQL without Claude."""
    comp_type = context.get("component_type", "unknown")
    model_name = context["model_name"]
    columns = context.get("columns", [])
    upstream_models = context.get("upstream_models", [])
    upstream_sources = context.get("upstream_sources", [])

    # Build upstream ref expressions
    refs = [f"{{{{ ref('{m}') }}}}" for m in upstream_models]
    source_refs = []
    for s in upstream_sources:
        parts = s.split(".", 1)
        if len(parts) == 2:
            source_refs.append(f"{{{{ source('{parts[0]}', '{parts[1]}') }}}}")
        else:
            source_refs.append(f"{{{{ source('raw', '{s}') }}}}")

    all_refs = refs + source_refs
    primary_ref = all_refs[0] if all_refs else "{{ source('raw', 'TODO') }}"

    # Route to appropriate mapper based on component type
    # Source components (tDBInput, etc.)
    if comp_type in (
        TalendComponentType.TDBINPUT.value,
        TalendComponentType.TMYSQLINPUT.value,
        TalendComponentType.TPOSTGRESINPUT.value,
        TalendComponentType.TORACLEINPUT.value,
        TalendComponentType.TFILEINPUTDELIMITED.value,
    ):
        table = context.get("db_table", model_name)
        schema = context.get("db_schema", "raw")
        sql_query = context.get("talend_logic", "")
        if "SQL Query:" in sql_query:
            sql_query = sql_query.split("SQL Query:\n", 1)[-1].split("\n\n")[0]
        else:
            sql_query = None
        return map_db_input(table, schema, sql_query)

    # tMap — the most complex component
    if comp_type == TalendComponentType.TMAP.value:
        talend_logic = context.get("talend_logic", "")

        # Extract Talend input/lookup table names from talend_logic
        talend_input_names: list[str] = []
        talend_lookup_names: list[str] = []
        for line in talend_logic.split("\n"):
            stripped = line.strip()
            if stripped.startswith("Input tables:"):
                talend_input_names = [n.strip() for n in stripped.replace("Input tables:", "").strip().split(",") if n.strip()]
            elif stripped.startswith("Lookup tables:"):
                talend_lookup_names = [n.strip() for n in stripped.replace("Lookup tables:", "").strip().split(",") if n.strip()]

        # Build ref expressions for all upstreams (positional)
        ref_exprs: list[tuple[str, str]] = []
        for m in upstream_models:
            ref_exprs.append((m, f"{{{{ ref('{m}') }}}}"))
        for s in upstream_sources:
            parts = s.split(".", 1)
            if len(parts) == 2:
                ref_exprs.append((parts[1], f"{{{{ source('{parts[0]}', '{parts[1]}') }}}}"))
            else:
                ref_exprs.append((s, f"{{{{ source('raw', '{s}') }}}}"))

        # Map Talend connection names → dbt ref expressions (by position)
        tmap_upstream_refs: dict[str, str] = {}
        all_talend_names = talend_input_names + talend_lookup_names
        if all_talend_names:
            # Use Talend names as CTE aliases, mapped positionally to ref expressions
            for i, talend_name in enumerate(all_talend_names):
                if i < len(ref_exprs):
                    tmap_upstream_refs[talend_name] = ref_exprs[i][1]
        else:
            # No Talend names found — use actual table names
            for actual_name, ref_expr in ref_exprs:
                tmap_upstream_refs[actual_name] = ref_expr

        # Parse output mappings, join keys, etc. from talend_logic
        output_mappings: list[dict] = []
        join_keys: list[dict] = []
        join_type = "LEFT_OUTER"
        filter_expressions: list[str] = []

        if "Output mappings:" in talend_logic:
            in_mappings = False
            for line in talend_logic.split("\n"):
                stripped = line.strip()
                if stripped.startswith("Join key:"):
                    parts = stripped.replace("Join key:", "").strip().split(" = ")
                    if len(parts) == 2:
                        join_keys.append({"input_column": parts[0].strip(), "lookup_column": parts[1].strip()})
                elif stripped.startswith("Join type:"):
                    join_type = stripped.replace("Join type:", "").strip()
                elif stripped == "Output mappings:":
                    in_mappings = True
                elif in_mappings and " = " in stripped and not stripped.startswith(("Join", "Input", "Lookup", "Filter", "tMap", "Component")):
                    parts = stripped.split(" = ", 1)
                    col_name = parts[0].strip()
                    expression = parts[1].strip()
                    output_mappings.append({"column_name": col_name, "expression": expression, "type": "id_String"})

        if "Filters:" in talend_logic:
            filter_line = talend_logic.split("Filters:", 1)[1].split("\n")[0].strip()
            if filter_line:
                filter_expressions = [f.strip() for f in filter_line.split(";") if f.strip()]

        return map_tmap(
            upstream_refs=tmap_upstream_refs,
            output_mappings=output_mappings,
            join_keys=join_keys,
            join_type=join_type,
            filter_expressions=filter_expressions,
            columns=columns,
        )

    # tFilterRow
    if comp_type == TalendComponentType.TFILTERROW.value:
        condition = ""
        talend_logic = context.get("talend_logic", "")
        if "Filter condition:" in talend_logic:
            condition = talend_logic.split("Filter condition:", 1)[-1].strip().split("\n")[0]
        return map_filter_row(primary_ref, condition, columns)

    # tAggregateRow — extract structured aggregate data
    if comp_type == TalendComponentType.TAGGREGATEROW.value:
        talend_logic = context.get("talend_logic", "")
        agg_ops = []
        group_by = []

        for line in talend_logic.split("\n"):
            line = line.strip()
            if line.startswith("GROUP BY:"):
                group_by = [c.strip() for c in line.replace("GROUP BY:", "").strip().split(",") if c.strip()]
            elif " = " in line and "(" in line and not line.startswith("Aggregation") and not line.startswith("Component"):
                # Parse: output_col = FUNC(input_col)
                parts = line.split(" = ", 1)
                if len(parts) == 2:
                    col_name = parts[0].strip()
                    func_expr = parts[1].strip()
                    # Extract function and input: SUM(total_amount) → func=SUM, input=total_amount
                    import re
                    match = re.match(r"(\w+)\(([^)]+)\)", func_expr)
                    if match:
                        agg_ops.append({
                            "function": match.group(1),
                            "input_column": match.group(2),
                            "output_column": col_name,
                        })

        return map_aggregate_row(primary_ref, group_by, agg_ops, columns)

    # tUniqRow — extract unique keys
    if comp_type == TalendComponentType.TUNIQROW.value:
        talend_logic = context.get("talend_logic", "")
        unique_keys = []
        # The columns marked as is_pk are typically the unique keys
        for col in columns:
            if col.get("is_pk"):
                unique_keys.append(col["name"])
        return map_uniq_row(primary_ref, unique_keys, columns)

    # tJoin
    if comp_type == TalendComponentType.TJOIN.value:
        lookup_ref = all_refs[1] if len(all_refs) > 1 else "{{ ref('TODO_lookup') }}"
        return map_join(primary_ref, lookup_ref, [], "LEFT JOIN", columns)

    # tUnite
    if comp_type == TalendComponentType.TUNITE.value:
        return map_unite(all_refs)

    # Sink components (tDBOutput) — simple passthrough from upstream
    if comp_type in (
        TalendComponentType.TDBOUTPUT.value,
        TalendComponentType.TMYSQLOUTPUT.value,
        TalendComponentType.TPOSTGRESOUTPUT.value,
        TalendComponentType.TORACLEOUTPUT.value,
        TalendComponentType.TFILEOUTPUTDELIMITED.value,
    ):
        return map_generic_passthrough(primary_ref, f"Mart model migrated from Talend")

    # Default: passthrough
    return map_generic_passthrough(primary_ref, f"Migrated from Talend {comp_type}")


def generate_schema_yaml(context: dict) -> str:
    """Generate a basic schema.yml entry from column metadata."""
    model_name = context["model_name"]
    layer = context["layer"]
    columns = context.get("columns", [])
    upstream_models = context.get("upstream_models", [])

    lines = [f"  - name: {model_name}"]
    readable_name = model_name.replace("_", " ")
    lines.append(f"    description: '{layer.capitalize()} model: {readable_name}'")
    lines.append("    columns:")

    for col in columns:
        name = col.get("name", "")
        dtype = col.get("type", "unknown")
        nullable = col.get("nullable", True)
        is_pk = col.get("is_pk", False)

        lines.append(f"      - name: {name}")
        desc_parts = [dtype]
        if is_pk:
            desc_parts.append("primary key")
        lines.append(f"        description: '{', '.join(desc_parts)}'")

        tests = []
        if is_pk:
            tests = ["not_null", "unique"]
        elif not nullable and name not in ("created_at", "updated_at"):
            tests = ["not_null"]
        elif name in ("status", "method", "carrier", "currency", "country_code", "country"):
            tests = ["not_null"]

        if tests:
            lines.append("        tests:")
            for t in tests:
                lines.append(f"          - {t}")

    return "\n".join(lines)
