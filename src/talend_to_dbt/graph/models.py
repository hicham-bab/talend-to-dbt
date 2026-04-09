"""Pydantic models for the classified dependency graph."""

from __future__ import annotations

from typing import Optional
from pydantic import BaseModel, Field


LayerType = str  # "source" | "staging" | "intermediate" | "mart"


class ClassifiedNode(BaseModel):
    """A node in the dependency graph — maps to one future dbt model."""

    # Identity
    talend_job_name: str
    talend_component_name: str
    component_type: str

    # Classification
    layer: LayerType
    confidence: float
    dbt_model_name: str = ""

    # Graph topology
    in_degree: int = 0
    out_degree: int = 0
    upstream_nodes: list[str] = Field(default_factory=list)
    downstream_nodes: list[str] = Field(default_factory=list)

    # Talend metadata for generation
    sql_query: Optional[str] = None
    tmap_config: Optional[dict] = None
    filter_condition: Optional[str] = None
    aggregate_ops: list[dict] = Field(default_factory=list)
    group_by_columns: list[str] = Field(default_factory=list)
    schema_columns: list[dict] = Field(default_factory=list)
    db_table: Optional[str] = None
    db_schema: Optional[str] = None

    # Mesh metadata
    domain: Optional[str] = None
    access_level: str = "protected"

    @property
    def node_id(self) -> str:
        return f"{self.talend_job_name}.{self.talend_component_name}"

    @property
    def is_source(self) -> bool:
        return self.layer == "source"


class ClassifiedDAG(BaseModel):
    """The full classified dependency graph ready for code generation."""

    nodes: list[ClassifiedNode] = Field(default_factory=list)
    edges: list[tuple[str, str]] = Field(default_factory=list)
    job_dependencies: list[tuple[str, str]] = Field(default_factory=list)
    cycles_removed: list[tuple[str, str]] = Field(default_factory=list)
    mesh_domains: list[str] = Field(default_factory=list)

    def get_node(self, node_id: str) -> Optional[ClassifiedNode]:
        for n in self.nodes:
            if n.node_id == node_id:
                return n
        return None

    def sources(self) -> list[ClassifiedNode]:
        return [n for n in self.nodes if n.layer == "source"]

    def non_sources(self) -> list[ClassifiedNode]:
        return [n for n in self.nodes if n.layer != "source"]

    def nodes_by_domain(self, domain: str) -> list[ClassifiedNode]:
        return [n for n in self.nodes if n.domain == domain]

    def topological_order(self) -> list[ClassifiedNode]:
        """Return non-source nodes in topological order."""
        import networkx as nx

        g = nx.DiGraph()
        for n in self.nodes:
            g.add_node(n.node_id)
        for src, dst in self.edges:
            g.add_edge(src, dst)

        try:
            order = list(nx.topological_sort(g))
        except nx.NetworkXUnfeasible:
            order = [n.node_id for n in self.nodes]

        node_map = {n.node_id: n for n in self.nodes}
        return [node_map[nid] for nid in order if nid in node_map and not node_map[nid].is_source]
