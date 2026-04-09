"""Multi-project dbt Mesh scaffolder."""

from __future__ import annotations

import asyncio
import logging
import re
from collections import defaultdict
from pathlib import Path
from typing import Callable, Optional

import anthropic
from jinja2 import Environment, FileSystemLoader, select_autoescape

from ..extraction.models import TalendProject
from ..generation.claude_rewriter import ClaudeRewriter
from ..generation.claude_schema import ClaudeSchemaWriter
from ..generation.context_builder import ContextBuilder
from ..generation.rule_based_rewriter import generate_schema_yaml, rewrite_to_dbt
from ..graph.models import ClassifiedDAG, ClassifiedNode
from ..platform.adapter import PlatformAdapter

logger = logging.getLogger(__name__)

_LAYER_DIRS = {
    "staging": "staging",
    "intermediate": "intermediate",
    "mart": "marts",
    "source": None,
}

_CONCURRENCY = 10


class MeshScaffolder:
    """Generate a multi-project dbt Mesh from a classified DAG with domain assignments."""

    def __init__(
        self,
        dag: ClassifiedDAG,
        project: TalendProject,
        output_dir: Path,
        adapter: PlatformAdapter,
        mesh_result: dict,
        api_key: str = "",
        model: str = "claude-sonnet-4-6",
    ):
        self.dag = dag
        self.project = project
        self.output_dir = Path(output_dir)
        self.adapter = adapter
        self.mesh_result = mesh_result
        self.domains = mesh_result.get("domains", [])

        self.use_claude = bool(api_key)
        if self.use_claude:
            client = anthropic.Anthropic(api_key=api_key)
            self.rewriter = ClaudeRewriter(client, model=model)
            self.schema_writer = ClaudeSchemaWriter(client, model=model)
        else:
            self.rewriter = None
            self.schema_writer = None

        self.context_builder = ContextBuilder(dag)
        self._templates_dir = Path(__file__).parent / "templates"

        # Assign nodes to domains
        self._assign_domains()

    def _assign_domains(self):
        """Assign each node to a domain based on mesh detection results."""
        job_to_domain = {}
        for domain in self.domains:
            for job_name in domain.get("jobs", []):
                job_to_domain[job_name] = domain["name"]

        for node in self.dag.nodes:
            if node.talend_job_name in job_to_domain:
                node.domain = job_to_domain[node.talend_job_name]
            else:
                node.domain = "shared"

        # Identify domain list
        all_domains = set(n.domain for n in self.dag.nodes if n.domain)
        self.dag.mesh_domains = sorted(all_domains)

    def _jinja_env(self) -> Environment:
        return Environment(
            loader=FileSystemLoader(str(self._templates_dir)),
            autoescape=select_autoescape([]),
            trim_blocks=True,
            lstrip_blocks=True,
        )

    async def scaffold(
        self,
        progress_cb: Optional[Callable[[str], None]] = None,
    ) -> Path:
        """Generate the multi-project dbt Mesh. Returns output directory path."""

        def emit(msg: str):
            logger.info(msg)
            if progress_cb:
                progress_cb(msg)

        emit(f"Creating Mesh structure at {self.output_dir} ({len(self.dag.mesh_domains)} domains)")

        # Detect cross-domain public models
        public_models = self._detect_public_models()

        # Detect cross-domain dependencies
        domain_deps = self._detect_domain_dependencies()

        for domain_name in self.dag.mesh_domains:
            domain_dir = self.output_dir / self._sanitize_name(domain_name)
            project_name = self._sanitize_name(domain_name)

            emit(f"  Creating project: {project_name}")

            domain_nodes = [n for n in self.dag.nodes if n.domain == domain_name]
            domain_sources = [n for n in domain_nodes if n.layer == "source"]
            domain_models = [n for n in domain_nodes if n.layer != "source"]

            # Create project structure
            self._create_project_dirs(domain_dir)
            self._write_project_yml(domain_dir, project_name)
            self._write_profiles_yml(domain_dir, project_name)
            self._write_sources_yml(domain_dir, domain_sources)

            # Write dependencies.yml if this domain consumes from others
            upstream_domains = domain_deps.get(domain_name, set())
            if upstream_domains:
                self._write_dependencies_yml(domain_dir, upstream_domains)
                emit(f"    Dependencies: {', '.join(upstream_domains)}")

            # Generate models
            emit(f"    Generating {len(domain_models)} models")

            schema_entries = []
            sem = asyncio.Semaphore(_CONCURRENCY)

            async def process(node: ClassifiedNode):
                async with sem:
                    ctx = self.context_builder.build_context(node)

                    # Rewrite cross-domain refs to use 2-arg ref
                    ctx = self._rewrite_cross_domain_refs(ctx, node, domain_name)

                    loop = asyncio.get_event_loop()
                    if self.use_claude and self.rewriter and self.schema_writer:
                        dbt_sql = await loop.run_in_executor(None, self.rewriter.rewrite, ctx)
                        schema_yaml = await loop.run_in_executor(None, self.schema_writer.generate, ctx, dbt_sql)
                    else:
                        dbt_sql = rewrite_to_dbt(ctx)
                        schema_yaml = generate_schema_yaml(ctx)

                    dbt_sql = self.adapter.adapt_sql(dbt_sql)
                    self._write_model(domain_dir, node, dbt_sql)
                    emit(f"    Done: {node.dbt_model_name}")
                    return schema_yaml

            # Process in topological order within this domain
            ordered = self._topological_order_for_domain(domain_name)
            tasks = [process(node) for node in ordered]
            results = await asyncio.gather(*tasks)
            schema_entries = [r for r in results if r]

            # Write schema.yml with contract enforcement for public models
            self._write_schema_yml(domain_dir, schema_entries, public_models, domain_name)

        emit(f"Mesh project written to {self.output_dir}")
        return self.output_dir

    def _detect_public_models(self) -> set[str]:
        """Find models that are consumed by nodes in other domains."""
        public = set()
        node_map = {n.node_id: n for n in self.dag.nodes}

        for node in self.dag.nodes:
            for upstream_id in node.upstream_nodes:
                upstream = node_map.get(upstream_id)
                if upstream and upstream.domain != node.domain and upstream.layer != "source":
                    public.add(upstream.dbt_model_name)

        return public

    def _detect_domain_dependencies(self) -> dict[str, set[str]]:
        """Find which domains depend on which other domains."""
        deps: dict[str, set[str]] = defaultdict(set)
        node_map = {n.node_id: n for n in self.dag.nodes}

        for node in self.dag.nodes:
            for upstream_id in node.upstream_nodes:
                upstream = node_map.get(upstream_id)
                if upstream and upstream.domain and node.domain and upstream.domain != node.domain:
                    deps[node.domain].add(self._sanitize_name(upstream.domain))

        return dict(deps)

    def _rewrite_cross_domain_refs(self, ctx: dict, node: ClassifiedNode, domain_name: str) -> dict:
        """Replace single-arg ref() with two-arg ref() for cross-domain models."""
        node_map = {n.node_id: n for n in self.dag.nodes}
        new_upstream_models = []

        for upstream_id in node.upstream_nodes:
            upstream = node_map.get(upstream_id)
            if upstream is None or upstream.layer == "source":
                continue
            if upstream.domain != domain_name:
                # Cross-domain: use project_name.model_name format
                upstream_project = self._sanitize_name(upstream.domain)
                new_upstream_models.append(f"{upstream_project}.{upstream.dbt_model_name}")
            else:
                new_upstream_models.append(upstream.dbt_model_name)

        ctx = dict(ctx)
        ctx["upstream_models"] = new_upstream_models
        return ctx

    def _topological_order_for_domain(self, domain_name: str) -> list[ClassifiedNode]:
        """Get topological order for nodes within a specific domain."""
        domain_nodes = {n.node_id for n in self.dag.nodes if n.domain == domain_name and n.layer != "source"}
        ordered = self.dag.topological_order()
        return [n for n in ordered if n.node_id in domain_nodes]

    def _sanitize_name(self, name: str) -> str:
        name = re.sub(r"[^a-z0-9_]", "_", name.lower())
        return re.sub(r"_+", "_", name).strip("_")

    def _create_project_dirs(self, project_dir: Path):
        for subdir in [
            "models/staging", "models/intermediate", "models/marts",
            "analyses", "tests", "seeds", "macros", "snapshots",
        ]:
            (project_dir / subdir).mkdir(parents=True, exist_ok=True)

    def _write_project_yml(self, project_dir: Path, project_name: str):
        env = self._jinja_env()
        tmpl = env.get_template("dbt_project.yml.j2")
        platform_config = self.adapter.dbt_project_config()
        materializations = self.adapter.materialization_defaults()
        content = tmpl.render(
            project_name=project_name,
            platform_config=platform_config,
            materializations=materializations,
        )
        (project_dir / "dbt_project.yml").write_text(content)

    def _write_profiles_yml(self, project_dir: Path, project_name: str):
        content = self.adapter.profiles_yml()
        # Replace the default project name with the domain project name
        lines = content.split("\n")
        if lines and ":" in lines[0]:
            lines[0] = f"{project_name}:"
        (project_dir / "profiles.yml").write_text("\n".join(lines))

    def _write_sources_yml(self, project_dir: Path, source_nodes: list[ClassifiedNode]):
        if not source_nodes:
            return

        sources_by_schema: dict[str, list] = defaultdict(list)
        for node in source_nodes:
            schema = node.db_schema or "raw"
            table = node.db_table or node.dbt_model_name
            sources_by_schema[schema].append({
                "table_name": table,
                "columns": node.schema_columns,
            })

        env = self._jinja_env()
        tmpl = env.get_template("sources.yml.j2")
        content = tmpl.render(sources_by_schema=dict(sources_by_schema))
        (project_dir / "models" / "_sources.yml").write_text(content)

    def _write_dependencies_yml(self, project_dir: Path, upstream_domains: set[str]):
        env = self._jinja_env()
        tmpl = env.get_template("dependencies.yml.j2")
        content = tmpl.render(upstream_projects=sorted(upstream_domains))
        (project_dir / "dependencies.yml").write_text(content)

    def _write_model(self, project_dir: Path, node: ClassifiedNode, dbt_sql: str):
        subdir = _LAYER_DIRS.get(node.layer, "intermediate")
        if subdir is None:
            return
        filename = f"{node.dbt_model_name}.sql"
        path = project_dir / "models" / subdir / filename
        path.write_text(dbt_sql + "\n")

    def _write_schema_yml(
        self,
        project_dir: Path,
        entries: list[str],
        public_models: set[str],
        domain_name: str,
    ):
        header = "version: 2\n\nmodels:\n"
        body_parts = []
        for entry in entries:
            if not entry.strip():
                continue
            # Check if this model should be public (consumed cross-domain)
            # Look for the model name in the entry
            for public_name in public_models:
                if f"name: {public_name}" in entry:
                    # Add access and contract config
                    entry = entry.replace(
                        f"name: {public_name}",
                        f"name: {public_name}\n    access: public\n    config:\n      contract:\n        enforced: true",
                    )
                    break

            body_parts.append(
                "\n".join("  " + line for line in entry.splitlines())
            )

        body = "\n".join(body_parts)
        (project_dir / "models" / "_schema.yml").write_text(header + body + "\n")
