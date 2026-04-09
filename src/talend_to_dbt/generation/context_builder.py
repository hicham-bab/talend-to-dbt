"""Build per-model context packets for Claude calls."""

from __future__ import annotations

from ..graph.models import ClassifiedDAG, ClassifiedNode
from .prompts import build_talend_logic_description


class ContextBuilder:
    """
    For each non-source node, assemble:
    - upstream_models: list of dbt model names (ref())
    - upstream_sources: list of source identifiers (source())
    - columns: list of {name, type, nullable}
    - talend_logic: human-readable description of Talend component logic
    """

    def __init__(self, dag: ClassifiedDAG):
        self.dag = dag
        self._node_map = {n.node_id: n for n in dag.nodes}

    def build_context(self, node: ClassifiedNode) -> dict:
        upstream_models: list[str] = []
        upstream_sources: list[str] = []

        for upstream_id in node.upstream_nodes:
            upstream_node = self._node_map.get(upstream_id)
            if upstream_node is None:
                continue
            if upstream_node.layer == "source":
                schema = upstream_node.db_schema or "raw"
                table = upstream_node.db_table or upstream_node.dbt_model_name
                upstream_sources.append(f"{schema}.{table}")
            else:
                upstream_models.append(upstream_node.dbt_model_name)

        # Build talend logic description from node attributes
        node_attrs = {
            "component_type": node.component_type,
            "sql_query": node.sql_query,
            "tmap_config": node.tmap_config,
            "filter_condition": node.filter_condition,
            "aggregate_ops": node.aggregate_ops,
            "group_by_columns": node.group_by_columns,
        }
        talend_logic = build_talend_logic_description(node_attrs)

        return {
            "model_name": node.dbt_model_name,
            "layer": node.layer,
            "component_type": node.component_type,
            "confidence": node.confidence,
            "upstream_models": upstream_models,
            "upstream_sources": upstream_sources,
            "columns": node.schema_columns,
            "talend_logic": talend_logic,
            "db_table": node.db_table,
            "db_schema": node.db_schema,
        }
