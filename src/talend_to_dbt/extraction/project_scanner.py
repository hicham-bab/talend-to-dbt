"""Scan a Talend export directory and discover all job files."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Callable, Optional

from .context_parser import parse_context_file
from .models import TalendProject, TalendSchema
from .xml_parser import parse_item_file

logger = logging.getLogger(__name__)

Log = Callable[[str, str], None]


def _noop(level: str, msg: str) -> None:
    pass


def scan_talend_project(
    project_path: Path,
    log: Log = _noop,
) -> TalendProject:
    """
    Scan a Talend export directory and parse all job files.

    Supports both extracted project directories and flat exports.
    Looks for .item files in process/ or jobs/ subdirectories,
    and context files in context/ subdirectories.
    """
    project_path = Path(project_path)
    project_name = project_path.name

    log("step", f"Scanning Talend project at {project_path}")

    # Find all .item files (Talend job definitions)
    item_files = _find_item_files(project_path)
    log("info", f"Found {len(item_files)} .item files")

    # Parse each job
    jobs = []
    for item_path in item_files:
        log("detail", f"  Parsing {item_path.name}")
        job = parse_item_file(item_path)
        if job:
            jobs.append(job)
            comp_count = len(job.components)
            conn_count = len(job.connections)
            log("detail", f"    {comp_count} components, {conn_count} connections")

    # Find and parse context groups
    context_groups = {}
    context_files = _find_context_files(project_path)
    for ctx_path in context_files:
        groups = parse_context_file(ctx_path)
        context_groups.update(groups)

    if context_groups:
        log("info", f"Found {len(context_groups)} context group(s)")

    # Try to discover repository schemas
    repository_schemas: dict[str, TalendSchema] = {}

    # Build db_connections from context variables
    db_connections: dict[str, dict] = {}

    project = TalendProject(
        name=project_name,
        jobs=jobs,
        context_groups=context_groups,
        repository_schemas=repository_schemas,
        db_connections=db_connections,
    )

    log("step", (
        f"Project scanned: {len(jobs)} jobs, "
        f"{project.total_components} components, "
        f"{project.total_connections} connections"
    ))

    return project


def _find_item_files(root: Path) -> list[Path]:
    """Find all Talend .item files in the directory tree."""
    item_files = []

    # Standard Talend project structure locations
    search_dirs = [
        root / "process",
        root / "jobs",
        root / "Job Designs",
        root,  # Flat export
    ]

    seen = set()
    for search_dir in search_dirs:
        if not search_dir.exists():
            continue
        for item_path in search_dir.rglob("*.item"):
            # Skip metadata/context items
            if any(skip in str(item_path) for skip in ["context", "metadata", "routines", "sqlPatterns"]):
                continue
            resolved = item_path.resolve()
            if resolved not in seen:
                seen.add(resolved)
                item_files.append(item_path)

    return sorted(item_files, key=lambda p: p.name)


def _find_context_files(root: Path) -> list[Path]:
    """Find Talend context definition files."""
    context_files = []

    search_dirs = [
        root / "context",
        root / "contexts",
    ]

    for search_dir in search_dirs:
        if not search_dir.exists():
            continue
        for ctx_path in search_dir.rglob("*.item"):
            context_files.append(ctx_path)

    return sorted(context_files, key=lambda p: p.name)
