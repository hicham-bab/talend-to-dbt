"""Write the generated dbt project to disk."""

from __future__ import annotations

import asyncio
import logging
import re
from collections import defaultdict
from pathlib import Path
from typing import Callable, Optional

from jinja2 import Environment, FileSystemLoader, select_autoescape

from ..extraction.models import TalendProject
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


class ProjectScaffolder:
    def __init__(
        self,
        dag: ClassifiedDAG,
        project: TalendProject,
        output_dir: Path,
        adapter: PlatformAdapter,
        api_key: str = "",
        project_name: Optional[str] = None,
        model: str = "claude-sonnet-4-6",
        agent_mode: bool = False,
    ):
        self.dag = dag
        self.project = project
        self.output_dir = Path(output_dir)
        self.adapter = adapter
        self.agent_mode = agent_mode
        self.agent_tasks: list[dict] = []
        self.project_name = project_name or re.sub(
            r"[^a-z0-9_]", "_", project.name.lower()
        )

        self.use_claude = bool(api_key) and not agent_mode
        if self.use_claude:
            try:
                import anthropic
                from ..generation.claude_rewriter import ClaudeRewriter
                from ..generation.claude_schema import ClaudeSchemaWriter
                client = anthropic.Anthropic(api_key=api_key)
                self.rewriter = ClaudeRewriter(client, model=model)
                self.schema_writer = ClaudeSchemaWriter(client, model=model)
            except ImportError:
                logger.warning("anthropic package not installed, falling back to rule-based")
                self.use_claude = False
                self.rewriter = None
                self.schema_writer = None
        else:
            self.rewriter = None
            self.schema_writer = None

        self.context_builder = ContextBuilder(dag)
        self._templates_dir = Path(__file__).parent / "templates"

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
        """Generate the full dbt project. Returns output directory path."""

        def emit(msg: str):
            logger.info(msg)
            if progress_cb:
                progress_cb(msg)

        emit(f"Creating project structure at {self.output_dir}")
        self._create_directories()
        self._write_dbt_project_yml()
        self._write_profiles_yml()
        self._write_sources_yml()
        emit("Project scaffold written")

        # Generate models in topological order with concurrency
        ordered = self.dag.topological_order()
        emit(f"Generating {len(ordered)} models (concurrency={_CONCURRENCY})")

        schema_entries: list[str] = []
        sem = asyncio.Semaphore(_CONCURRENCY)

        async def process(node: ClassifiedNode):
            async with sem:
                ctx = self.context_builder.build_context(node)
                emit(f"  [{node.layer}] {node.dbt_model_name}")

                loop = asyncio.get_event_loop()

                if self.use_claude and self.rewriter and self.schema_writer:
                    dbt_sql = await loop.run_in_executor(
                        None, self.rewriter.rewrite, ctx
                    )
                    schema_yaml = await loop.run_in_executor(
                        None, self.schema_writer.generate, ctx, dbt_sql
                    )
                else:
                    dbt_sql = rewrite_to_dbt(ctx)
                    schema_yaml = generate_schema_yaml(ctx)

                # Apply platform adaptation
                dbt_sql = self.adapter.adapt_sql(dbt_sql)

                # In agent mode, collect enhancement tasks for parent session
                if self.agent_mode:
                    from .._agent_tasks import collect_agent_tasks
                    collect_agent_tasks(self.agent_tasks, ctx, node, dbt_sql)

                self._write_model(node, dbt_sql)
                emit(f"  Done: {node.dbt_model_name}")
                return schema_yaml

        tasks = [process(node) for node in ordered]
        results = await asyncio.gather(*tasks)
        schema_entries.extend(r for r in results if r)

        self._write_schema_yml(schema_entries)

        # In agent mode, write tasks file for parent Claude session
        if self.agent_mode and self.agent_tasks:
            self._write_agent_tasks()
            emit(f"Agent tasks written ({len(self.agent_tasks)} models to enhance)")

        emit(f"Project written to {self.output_dir}")
        return self.output_dir

    def _write_agent_tasks(self):
        """Write enhancement tasks for the parent Claude session."""
        import json

        tasks_data = {
            "description": "Enhancement tasks for Claude Code agent session",
            "project_dir": str(self.output_dir),
            "total_models": len(self.agent_tasks),
            "instructions": (
                "For each task below, read the current SQL file, improve it using the "
                "talend_logic context, and write the enhanced SQL back. Then update "
                "_schema.yml with richer descriptions and tests."
            ),
            "tasks": self.agent_tasks,
        }
        tasks_file = self.output_dir / ".agent_tasks.json"
        tasks_file.write_text(json.dumps(tasks_data, indent=2))


    def _create_directories(self):
        for subdir in [
            "models/staging", "models/intermediate", "models/marts",
            "analyses", "tests", "seeds", "macros", "snapshots",
        ]:
            (self.output_dir / subdir).mkdir(parents=True, exist_ok=True)

    def _write_dbt_project_yml(self):
        env = self._jinja_env()
        tmpl = env.get_template("dbt_project.yml.j2")
        platform_config = self.adapter.dbt_project_config()
        materializations = self.adapter.materialization_defaults()
        content = tmpl.render(
            project_name=self.project_name,
            platform_config=platform_config,
            materializations=materializations,
        )
        (self.output_dir / "dbt_project.yml").write_text(content)

    def _write_profiles_yml(self):
        content = self.adapter.profiles_yml()
        (self.output_dir / "profiles.yml").write_text(content)

    def _write_sources_yml(self):
        source_nodes = self.dag.sources()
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
        (self.output_dir / "models" / "_sources.yml").write_text(content)

    def _write_model(self, node: ClassifiedNode, dbt_sql: str):
        subdir = _LAYER_DIRS.get(node.layer, "intermediate")
        if subdir is None:
            return
        filename = f"{node.dbt_model_name}.sql"
        path = self.output_dir / "models" / subdir / filename
        path.write_text(dbt_sql + "\n")

    def _write_schema_yml(self, entries: list[str]):
        header = "version: 2\n\nmodels:\n"
        body = "\n".join(
            "\n".join("  " + line for line in entry.splitlines())
            for entry in entries
            if entry.strip()
        )
        (self.output_dir / "models" / "_schema.yml").write_text(header + body + "\n")
