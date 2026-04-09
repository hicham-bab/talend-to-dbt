"""API route handlers for talend-to-dbt web UI."""

from __future__ import annotations

import asyncio
import io
import json
import logging
import os
import shutil
import tempfile
import zipfile
from pathlib import Path
from typing import AsyncIterator, Optional

from fastapi import APIRouter, File, HTTPException, Query, UploadFile
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from sse_starlette.sse import EventSourceResponse

from ..cost.comparator import estimate_from_project, generate_report
from ..extraction.project_scanner import scan_talend_project
from ..graph.classifier import LayerClassifier
from ..graph.lineage_builder import LineageBuilder
from ..graph.mesh_detector import MeshDetector
from ..graph.models import ClassifiedDAG
from ..output.scaffolder import ProjectScaffolder
from ..output.validator import ValidationRunner
from ..platform.adapter import get_adapter
from ..platform.models import DataPlatform, PlatformConfig

logger = logging.getLogger(__name__)
router = APIRouter()

_state: dict = {}


class MigrateRequest(BaseModel):
    platform: str = "databricks"
    project_name: Optional[str] = None
    model: str = "claude-sonnet-4-6"


# ── /api/upload — Upload Talend export ZIP/directory ──

@router.post("/api/upload")
async def upload(file: UploadFile = File(...)):
    """Upload a Talend export ZIP file. Extracts to a temp directory."""
    tmp_dir = Path(tempfile.mkdtemp(prefix="talend_"))

    if file.filename and file.filename.endswith(".zip"):
        content = await file.read()
        with zipfile.ZipFile(io.BytesIO(content)) as zf:
            zf.extractall(tmp_dir)
    else:
        # Single .item file
        item_dir = tmp_dir / "process"
        item_dir.mkdir(parents=True, exist_ok=True)
        content = await file.read()
        (item_dir / file.filename).write_bytes(content)

    _state["upload_dir"] = str(tmp_dir)
    return {"status": "ok", "path": str(tmp_dir)}


# ── /api/analyze — SSE stream of analysis ──

@router.post("/api/analyze")
async def analyze(req: MigrateRequest):
    """SSE stream: parse Talend, build graph, classify, return lineage."""
    upload_dir = _state.get("upload_dir")
    if not upload_dir:
        raise HTTPException(status_code=400, detail="Upload a Talend export first via /api/upload")

    async def stream() -> AsyncIterator[dict]:
        def emit(level: str, msg: str) -> dict:
            return {"event": "log", "data": json.dumps({"level": level, "message": msg})}

        try:
            loop = asyncio.get_event_loop()

            # Phase 1: Parse
            yield emit("step", "Phase 1: Parsing Talend project")
            project = await loop.run_in_executor(
                None, scan_talend_project, Path(upload_dir)
            )
            _state["project"] = project
            yield emit("info", f"Found {len(project.jobs)} jobs, {project.total_components} components")

            # Phase 2: Build lineage
            yield emit("step", "Phase 2: Building lineage graph")
            builder = LineageBuilder(project)
            graph = await loop.run_in_executor(None, builder.build)
            yield emit("info", f"Graph: {graph.number_of_nodes()} nodes, {graph.number_of_edges()} edges")

            # Phase 3: Classify
            yield emit("step", "Phase 3: Classifying into dbt layers")
            classifier = LayerClassifier(graph, project)
            dag = await loop.run_in_executor(None, classifier.classify)
            _state["dag"] = dag
            _state["graph"] = graph
            yield emit("info", f"{len(dag.sources())} sources, {len(dag.non_sources())} models")

            # Phase 3b: Mesh detection
            yield emit("step", "Phase 3b: Analyzing for dbt Mesh")
            detector = MeshDetector(project, graph)
            mesh_result = await loop.run_in_executor(None, detector.detect)
            _state["mesh_result"] = mesh_result
            if mesh_result["recommend_mesh"]:
                domain_names = [d["name"] for d in mesh_result["domains"]]
                yield emit("info", f"Mesh recommended: domains = {domain_names}")
            else:
                yield emit("info", "Single project recommended")

            # Build ReactFlow payload
            nodes = [
                {
                    "id": n.node_id,
                    "data": {
                        "label": n.dbt_model_name,
                        "layer": n.layer,
                        "confidence": round(n.confidence, 2),
                        "component_type": n.component_type,
                        "job_name": n.talend_job_name,
                        "db_table": n.db_table,
                        "in_degree": n.in_degree,
                        "out_degree": n.out_degree,
                        "upstream": n.upstream_nodes,
                        "downstream": n.downstream_nodes,
                    },
                    "position": {"x": 0, "y": 0},
                    "type": "custom",
                }
                for n in dag.nodes
            ]
            edges = [
                {"id": f"{s}->{t}", "source": s, "target": t, "animated": True}
                for s, t in dag.edges
            ]
            stats = {
                "jobs": len(project.jobs),
                "components": project.total_components,
                "nodes": len(dag.nodes),
                "edges": len(dag.edges),
                "sources": len(dag.sources()),
                "models_to_generate": len(dag.non_sources()),
                "mesh_recommended": mesh_result["recommend_mesh"],
                "platform": req.platform,
            }

            yield {
                "event": "done",
                "data": json.dumps({"nodes": nodes, "edges": edges, "stats": stats}),
            }

        except Exception as e:
            logger.exception("Analysis failed")
            yield {"event": "error", "data": json.dumps({"message": str(e)})}

    return EventSourceResponse(stream())


# ── /api/generate — SSE stream of dbt generation ──

@router.get("/api/generate")
async def generate(
    output_dir: str = Query(default="./output/dbt_project"),
    platform: str = Query(default="databricks"),
    project_name: Optional[str] = Query(default=None),
    model: str = Query(default="claude-sonnet-4-6"),
):
    dag: ClassifiedDAG = _state.get("dag")
    project = _state.get("project")
    if dag is None or project is None:
        raise HTTPException(status_code=400, detail="Run /api/analyze first")

    try:
        data_platform = DataPlatform(platform.lower())
    except ValueError:
        raise HTTPException(status_code=400, detail=f"Unknown platform: {platform}")

    platform_config = PlatformConfig(platform=data_platform)
    adapter = get_adapter(platform_config)
    api_key = os.environ.get("ANTHROPIC_API_KEY", "")

    async def event_stream() -> AsyncIterator[dict]:
        output_path = Path(output_dir)
        generated: list[str] = []
        errors: list[str] = []

        scaffolder = ProjectScaffolder(
            dag=dag,
            project=project,
            output_dir=output_path,
            adapter=adapter,
            api_key=api_key,
            project_name=project_name,
            model=model,
        )

        queue: asyncio.Queue = asyncio.Queue()

        async def scaffold_task():
            async def q_emit(msg: str):
                await queue.put(("log", "info", msg))

            try:
                await scaffolder.scaffold(
                    progress_cb=lambda msg: asyncio.get_event_loop().call_soon_threadsafe(
                        queue.put_nowait, ("log", "info", msg)
                    )
                )
            except Exception as e:
                await queue.put(("error", str(e), ""))

            # Cost report
            from ..cost.comparator import estimate_from_project, generate_report
            comparison = estimate_from_project(project, platform=platform)
            report = generate_report(comparison)
            report_path = output_path / "COST_COMPARISON.md"
            report_path.write_text(report)
            await queue.put(("log", "info", f"Cost report: ${comparison.annual_savings:,.0f}/yr savings"))

            # Validation
            validator = ValidationRunner(output_path)
            val = validator.run_parse()
            if val.success:
                await queue.put(("log", "info", "dbt parse: PASSED"))
            else:
                for err in val.errors[:3]:
                    await queue.put(("log", "warn", f"dbt parse: {err}"))

            _state["output_path"] = str(output_path)
            await queue.put(("done", "", ""))

        asyncio.create_task(scaffold_task())

        while True:
            item = await queue.get()
            kind = item[0]
            if kind == "log":
                _, level, msg = item
                yield {"event": "log", "data": json.dumps({"level": level, "message": msg})}
            elif kind == "error":
                yield {"event": "error", "data": json.dumps({"message": item[1]})}
                break
            elif kind == "done":
                yield {
                    "event": "done",
                    "data": json.dumps({
                        "output_path": str(_state.get("output_path", "")),
                        "stats": {"generated": len(dag.non_sources())},
                    }),
                }
                break

    return EventSourceResponse(event_stream())


# ── /api/download — Download generated project as ZIP ──

@router.get("/api/download")
async def download():
    output_path = _state.get("output_path")
    if not output_path or not Path(output_path).exists():
        raise HTTPException(status_code=404, detail="No generated project. Run /api/generate first.")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        base = Path(output_path)
        for f in base.rglob("*"):
            if f.is_file():
                zf.write(f, f.relative_to(base.parent))
    buf.seek(0)
    return StreamingResponse(
        buf, media_type="application/zip",
        headers={"Content-Disposition": "attachment; filename=dbt_project.zip"},
    )


# ── /api/cost — Get cost comparison data ──

@router.get("/api/cost")
async def cost(platform: str = Query(default="databricks")):
    project = _state.get("project")
    if project is None:
        raise HTTPException(status_code=400, detail="Run /api/analyze first")

    comparison = estimate_from_project(project, platform=platform)
    return {
        "current_annual": comparison.current_annual,
        "proposed_annual": comparison.proposed_annual,
        "annual_savings": comparison.annual_savings,
        "savings_percentage": comparison.savings_percentage,
        "payback_months": comparison.payback_months,
        "migration_hours": comparison.migration.total_hours,
        "migration_days": comparison.migration.total_days,
    }


@router.get("/api/health")
async def health():
    return {"status": "ok"}
