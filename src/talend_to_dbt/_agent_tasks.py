"""Agent mode: collect enhancement tasks for parent Claude session."""

from __future__ import annotations

from .generation.prompts import build_rewriter_prompt, build_schema_writer_prompt
from .graph.models import ClassifiedNode


def collect_agent_tasks(
    tasks: list[dict],
    ctx: dict,
    node: ClassifiedNode,
    current_sql: str,
) -> None:
    """Collect an enhancement task for models that would benefit from Claude."""
    # Skip simple passthrough models (tDBOutput) — rule-based is fine for these
    if node.component_type in ("tPostgresqlOutput", "tDBOutput", "tMysqlOutput",
                                "tOracleOutput", "tFileOutputDelimited"):
        return

    # Build the prompts that would have been sent to Claude
    system, user = build_rewriter_prompt(
        model_name=ctx["model_name"],
        layer=ctx["layer"],
        component_type=ctx["component_type"],
        upstream_models=ctx["upstream_models"],
        upstream_sources=ctx["upstream_sources"],
        columns=ctx["columns"],
        talend_logic=ctx["talend_logic"],
    )

    schema_system, schema_user = build_schema_writer_prompt(
        model_name=ctx["model_name"],
        layer=ctx["layer"],
        component_type=ctx["component_type"],
        columns=ctx["columns"],
        dbt_sql=current_sql,
        upstream_models=ctx["upstream_models"],
    )

    # Determine the model file path
    layer_dir = {
        "staging": "staging",
        "intermediate": "intermediate",
        "mart": "marts",
    }.get(node.layer, "intermediate")

    tasks.append({
        "model_name": ctx["model_name"],
        "layer": ctx["layer"],
        "component_type": ctx["component_type"],
        "sql_file": f"models/{layer_dir}/{ctx['model_name']}.sql",
        "current_sql": current_sql,
        "talend_logic": ctx["talend_logic"],
        "rewrite_prompt": {
            "system": system,
            "user": user,
        },
        "schema_prompt": {
            "system": schema_system,
            "user": schema_user,
        },
    })
