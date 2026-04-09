"""Build a networkx DAG from Talend job connections and cross-job dependencies."""

from __future__ import annotations

import logging
from typing import Callable

import networkx as nx

from ..extraction.models import (
    TalendComponentType,
    TalendConnection,
    TalendConnectionType,
    TalendJob,
    TalendProject,
)
from ..extraction.schema_parser import get_output_columns

logger = logging.getLogger(__name__)

Log = Callable[[str, str], None]


def _noop(level: str, msg: str) -> None:
    pass


class LineageBuilder:
    """Build a dependency graph from a Talend project."""

    def __init__(self, project: TalendProject):
        self.project = project
        self.graph = nx.DiGraph()
        self.cycles_removed: list[tuple[str, str]] = []

    def build(self, log: Log = _noop) -> nx.DiGraph:
        """Build the full lineage graph."""
        log("step", "Building lineage graph from Talend jobs")

        # Phase 1: Add nodes for each meaningful component
        self._add_component_nodes(log)

        # Phase 2: Add intra-job edges from data flow connections
        self._add_data_flow_edges(log)

        # Phase 3: Add cross-job edges from tRunJob references
        self._add_cross_job_edges(log)

        # Phase 4: Collapse passthrough components (tSortRow, tLogRow)
        self._collapse_passthrough_nodes(log)

        # Phase 5: Remove cycles
        self._remove_cycles(log)

        node_count = self.graph.number_of_nodes()
        edge_count = self.graph.number_of_edges()
        log("info", f"Lineage graph: {node_count} nodes, {edge_count} edges")

        return self.graph

    def _add_component_nodes(self, log: Log):
        """Add a graph node for each Talend component."""
        for job in self.project.jobs:
            for comp in job.components:
                node_id = f"{job.name}.{comp.unique_name}"
                columns = get_output_columns(comp)

                attrs = {
                    "job_name": job.name,
                    "component_name": comp.unique_name,
                    "component_type": comp.component_type.value,
                    "label": comp.label,
                    "is_source": comp.is_source,
                    "is_sink": comp.is_sink,
                    "is_passthrough": comp.is_passthrough,
                    "db_table": comp.db_table,
                    "db_schema": comp.db_schema,
                    "sql_query": comp.sql_query,
                    "filter_condition": comp.filter_condition,
                    "columns": columns,
                }

                if comp.tmap_config:
                    attrs["tmap_config"] = comp.tmap_config.model_dump()

                if comp.aggregate_operations:
                    attrs["aggregate_ops"] = [op.model_dump() for op in comp.aggregate_operations]
                    attrs["group_by_columns"] = comp.group_by_columns

                self.graph.add_node(node_id, **attrs)

        log("detail", f"  Added {self.graph.number_of_nodes()} component nodes")

    def _add_data_flow_edges(self, log: Log):
        """Add edges from data flow connections within each job."""
        edge_count = 0
        for job in self.project.jobs:
            for conn in job.data_flow_connections():
                source_id = f"{job.name}.{conn.source_component}"
                target_id = f"{job.name}.{conn.target_component}"

                if source_id in self.graph and target_id in self.graph:
                    self.graph.add_edge(source_id, target_id, connection_type=conn.connection_type.value)
                    edge_count += 1

        log("detail", f"  Added {edge_count} data flow edges")

    def _add_cross_job_edges(self, log: Log):
        """Add edges from tRunJob references (job-to-job dependencies)."""
        edge_count = 0
        job_map = {j.name: j for j in self.project.jobs}

        for job in self.project.jobs:
            for comp in job.components:
                if comp.component_type == TalendComponentType.TRUNJOB and comp.called_job_name:
                    called_job = job_map.get(comp.called_job_name)
                    if called_job:
                        # Connect tRunJob component to the sink components of the called job
                        caller_id = f"{job.name}.{comp.unique_name}"
                        for sink in called_job.sink_components():
                            callee_id = f"{called_job.name}.{sink.unique_name}"
                            if callee_id in self.graph:
                                self.graph.add_edge(callee_id, caller_id, connection_type="CROSS_JOB")
                                edge_count += 1

        if edge_count:
            log("detail", f"  Added {edge_count} cross-job edges")

    def _collapse_passthrough_nodes(self, log: Log):
        """Remove passthrough nodes (tSortRow, tLogRow) and reconnect edges."""
        to_remove = []
        for node_id, attrs in self.graph.nodes(data=True):
            if attrs.get("is_passthrough", False):
                predecessors = list(self.graph.predecessors(node_id))
                successors = list(self.graph.successors(node_id))
                # Reconnect: each predecessor → each successor
                for pred in predecessors:
                    for succ in successors:
                        self.graph.add_edge(pred, succ, connection_type="COLLAPSED")
                to_remove.append(node_id)

        for node_id in to_remove:
            self.graph.remove_node(node_id)

        if to_remove:
            log("detail", f"  Collapsed {len(to_remove)} passthrough nodes")

    def _remove_cycles(self, log: Log):
        """Detect and remove cycles by removing the weakest edge in each cycle."""
        try:
            cycles = list(nx.simple_cycles(self.graph))
        except Exception:
            cycles = []

        for cycle in cycles:
            if len(cycle) < 2:
                continue
            # Remove the last edge in the cycle
            u, v = cycle[-1], cycle[0]
            if self.graph.has_edge(u, v):
                self.graph.remove_edge(u, v)
                self.cycles_removed.append((u, v))
                log("warn", f"  Removed cycle edge: {u} → {v}")
