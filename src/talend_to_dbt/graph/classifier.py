"""Rule-based layer classification for Talend components into dbt layers."""

from __future__ import annotations

import logging
import re
from typing import Callable

import networkx as nx

from ..extraction.models import TalendComponentType, TalendProject
from ..extraction.schema_parser import get_output_columns
from .models import ClassifiedDAG, ClassifiedNode

logger = logging.getLogger(__name__)

Log = Callable[[str, str], None]


def _noop(level: str, msg: str) -> None:
    pass


# Prefixes for name-based classification of target tables
_SOURCE_PREFIXES = ("raw_", "src_", "source_", "landing_", "ingest_", "ext_")
_STAGING_PREFIXES = ("stg_", "staging_", "stage_", "clean_", "base_")
_MART_PREFIXES = ("fct_", "fact_", "dim_", "mart_", "rpt_", "report_")
_INTERMEDIATE_PREFIXES = ("int_", "intermediate_", "tmp_", "temp_", "agg_", "prep_")

# Component types that are sources
_SOURCE_TYPES = {
    TalendComponentType.TDBINPUT,
    TalendComponentType.TMYSQLINPUT,
    TalendComponentType.TPOSTGRESINPUT,
    TalendComponentType.TORACLEINPUT,
    TalendComponentType.TFILEINPUTDELIMITED,
    TalendComponentType.TFIXEDFLOWINPUT,
    TalendComponentType.TROWGENERATOR,
}

# Component types that are sinks/marts
_SINK_TYPES = {
    TalendComponentType.TDBOUTPUT,
    TalendComponentType.TMYSQLOUTPUT,
    TalendComponentType.TPOSTGRESOUTPUT,
    TalendComponentType.TORACLEOUTPUT,
    TalendComponentType.TFILEOUTPUTDELIMITED,
}


def _classify_component(
    component_type: str,
    table_name: str,
    in_degree: int,
    out_degree: int,
    has_lookup: bool,
) -> tuple[str, float]:
    """Classify a single component into a dbt layer with confidence score."""
    comp_type = TalendComponentType.from_string(component_type)

    # Rule 0: Source components (tDBInput, tFileInput, etc.)
    if comp_type in _SOURCE_TYPES:
        return "source", 0.95

    # Rule 1: Sink components (tDBOutput, tFileOutput)
    if comp_type in _SINK_TYPES:
        if table_name and table_name.startswith(_MART_PREFIXES):
            return "mart", 0.92
        return "mart", 0.88

    # Rule 2: tMap with lookups = intermediate (join logic)
    if comp_type == TalendComponentType.TMAP and has_lookup:
        return "intermediate", 0.85

    # Rule 3: tMap without lookups + single input = staging (rename/cast)
    if comp_type == TalendComponentType.TMAP and not has_lookup and in_degree <= 1:
        return "staging", 0.83

    # Rule 4: tAggregateRow = intermediate or mart
    if comp_type == TalendComponentType.TAGGREGATEROW:
        if out_degree <= 1:
            return "mart", 0.82
        return "intermediate", 0.80

    # Rule 5: tJoin = intermediate
    if comp_type == TalendComponentType.TJOIN:
        return "intermediate", 0.85

    # Rule 6: tFilterRow
    if comp_type == TalendComponentType.TFILTERROW:
        if in_degree <= 1:
            return "staging", 0.75
        return "intermediate", 0.75

    # Rule 7: tUniqRow = staging (dedup)
    if comp_type == TalendComponentType.TUNIQROW:
        return "staging", 0.80

    # Rule 8: Name-based overrides for target table
    if table_name:
        if table_name.startswith(_SOURCE_PREFIXES):
            return "source", 0.75
        if table_name.startswith(_STAGING_PREFIXES):
            return "staging", 0.70
        if table_name.startswith(_MART_PREFIXES):
            return "mart", 0.70
        if table_name.startswith(_INTERMEDIATE_PREFIXES):
            return "intermediate", 0.65

    # Rule 9: Topology fallback
    if in_degree == 0:
        return "source", 0.60
    if out_degree == 0:
        return "mart", 0.60
    if out_degree >= 3:
        return "intermediate", 0.60

    return "intermediate", 0.50


class LayerClassifier:
    """Classify Talend components into dbt layers."""

    def __init__(self, graph: nx.DiGraph, project: TalendProject):
        self.graph = graph
        self.project = project

    def classify(self, log: Log = _noop) -> ClassifiedDAG:
        log("step", "Classifying components into dbt layers")

        nodes: list[ClassifiedNode] = []

        for node_id, attrs in self.graph.nodes(data=True):
            job_name = attrs.get("job_name", "")
            comp_name = attrs.get("component_name", "")
            comp_type = attrs.get("component_type", "unknown")
            table_name = attrs.get("db_table") or ""
            in_deg = self.graph.in_degree(node_id)
            out_deg = self.graph.out_degree(node_id)

            # Check if tMap has lookup inputs
            tmap_config = attrs.get("tmap_config", {})
            has_lookup = bool(tmap_config.get("lookup_tables")) if tmap_config else False

            layer, confidence = _classify_component(
                comp_type, table_name, in_deg, out_deg, has_lookup,
            )

            label = attrs.get("label", "")
            tmap_config = attrs.get("tmap_config")
            dbt_name = self._make_dbt_name(
                layer, comp_type, table_name, comp_name, job_name,
                label=label, tmap_config=tmap_config,
            )

            upstream = [u for u, _ in self.graph.in_edges(node_id)]
            downstream = [v for _, v in self.graph.out_edges(node_id)]

            conf_pct = f"{confidence:.0%}"
            log(
                "classify",
                f"  {dbt_name:<32} ← {comp_type:<18} → {layer:<14} {conf_pct}  in={in_deg} out={out_deg}",
            )

            if confidence < 0.65:
                log("warn", f"  Low confidence on {dbt_name} ({conf_pct}) — review recommended")

            nodes.append(ClassifiedNode(
                talend_job_name=job_name,
                talend_component_name=comp_name,
                component_type=comp_type,
                layer=layer,
                confidence=confidence,
                dbt_model_name=dbt_name,
                in_degree=in_deg,
                out_degree=out_deg,
                upstream_nodes=upstream,
                downstream_nodes=downstream,
                sql_query=attrs.get("sql_query"),
                tmap_config=attrs.get("tmap_config"),
                filter_condition=attrs.get("filter_condition"),
                aggregate_ops=attrs.get("aggregate_ops", []),
                group_by_columns=attrs.get("group_by_columns", []),
                schema_columns=attrs.get("columns", []),
                db_table=attrs.get("db_table"),
                db_schema=attrs.get("db_schema"),
            ))

        # Deduplicate model names
        name_counts: dict[str, int] = {}
        for node in nodes:
            name = node.dbt_model_name
            if name in name_counts:
                name_counts[name] += 1
                node.dbt_model_name = f"{name}_{name_counts[name]}"
            else:
                name_counts[name] = 1

        edges = list(self.graph.edges())
        dag = ClassifiedDAG(nodes=nodes, edges=edges)

        # Summary
        by_layer: dict[str, int] = {}
        for n in nodes:
            by_layer[n.layer] = by_layer.get(n.layer, 0) + 1
        summary = "  ".join(f"{layer}: {count}" for layer, count in sorted(by_layer.items()))
        log("info", f"Classification complete — {summary}")

        return dag

    def _make_dbt_name(
        self, layer: str, comp_type: str, table_name: str, comp_name: str, job_name: str,
        label: str = "", tmap_config: dict | None = None,
    ) -> str:
        """Generate an idiomatic dbt model name."""
        import re as _re

        # Priority 1: Use target table name if available (most meaningful)
        base = table_name or ""
        base = base.strip('"').strip("'")
        if "." in base:
            base = base.split(".")[-1]

        # Priority 2: For tMap, use output table name from config
        if not base and tmap_config:
            output_tables = tmap_config.get("output_tables", [])
            if output_tables:
                base = output_tables[0]

        # Priority 3: Use the component label if meaningful
        if not base and label and label not in (comp_name, ""):
            # Clean label to snake_case
            base = _re.sub(r"[^a-zA-Z0-9]+", "_", label).lower().strip("_")

        # Priority 4: Derive from component type + job name
        if not base:
            job_base = _re.sub(r"[^a-z0-9_]", "_", job_name.lower()).strip("_")
            comp_suffix = {
                "tFilterRow": "filtered",
                "tMap": "mapped",
                "tAggregateRow": "summary",
                "tJoin": "joined",
                "tUniqRow": "deduped",
                "tUnite": "unioned",
            }.get(comp_type, "")
            if comp_suffix:
                base = f"{job_base}_{comp_suffix}"
            else:
                base = job_base

        # Ensure lowercase snake_case
        base = _re.sub(r"[^a-z0-9_]", "_", base.lower())
        base = _re.sub(r"_+", "_", base).strip("_")

        # Add layer prefix if not already present
        if layer == "staging" and not base.startswith(_STAGING_PREFIXES):
            return f"stg_{base}"
        if layer == "intermediate" and not base.startswith(_INTERMEDIATE_PREFIXES):
            return f"int_{base}"
        if layer == "source":
            return base

        return base
