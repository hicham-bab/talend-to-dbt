"""Detect domain boundaries for dbt Mesh multi-project structure."""

from __future__ import annotations

import logging
import re
from collections import Counter, defaultdict
from typing import Callable

import networkx as nx

from ..extraction.models import TalendProject

logger = logging.getLogger(__name__)

Log = Callable[[str, str], None]


def _noop(level: str, msg: str) -> None:
    pass


class MeshDetector:
    """Analyze a Talend project to determine if dbt Mesh is appropriate."""

    def __init__(self, project: TalendProject, graph: nx.DiGraph):
        self.project = project
        self.graph = graph

    def detect(self, log: Log = _noop) -> dict:
        """
        Analyze the project and return Mesh recommendation.

        Returns:
            {
                "recommend_mesh": bool,
                "confidence": float,
                "domains": [{"name": str, "jobs": [str], "reason": str}],
                "reasons": [str],
            }
        """
        log("step", "Analyzing project for dbt Mesh suitability")

        domains_by_folder = self._detect_by_folder()
        domains_by_schema = self._detect_by_target_schema()
        domains_by_prefix = self._detect_by_naming()

        # Merge detections
        all_domains = self._merge_detections(domains_by_folder, domains_by_schema, domains_by_prefix)

        reasons = []
        confidence = 0.0

        if len(all_domains) >= 2:
            confidence += 0.3
            reasons.append(f"Found {len(all_domains)} distinct domain(s)")

        # Check if domains have cross-domain dependencies (producer/consumer pattern)
        cross_deps = self._detect_cross_domain_deps(all_domains)
        if cross_deps:
            confidence += 0.2
            reasons.append(f"{len(cross_deps)} cross-domain dependencies detected")

        # Job count threshold
        total_jobs = len(self.project.jobs)
        if total_jobs >= 10:
            confidence += 0.2
            reasons.append(f"{total_jobs} jobs — complex enough to benefit from Mesh")

        # Cap at 1.0
        confidence = min(confidence, 1.0)
        recommend = confidence >= 0.5 and len(all_domains) >= 2

        result = {
            "recommend_mesh": recommend,
            "confidence": confidence,
            "domains": all_domains,
            "reasons": reasons,
        }

        if recommend:
            domain_names = [d["name"] for d in all_domains]
            log("info", f"Mesh recommended ({confidence:.0%}): domains = {domain_names}")
        else:
            log("info", f"Single project recommended ({confidence:.0%})")

        return result

    def _detect_by_folder(self) -> list[dict]:
        """Detect domains from Talend folder structure."""
        folder_jobs = defaultdict(list)
        for job in self.project.jobs:
            folder = job.folder or "default"
            # Use top-level folder as domain
            top_folder = folder.split("/")[0] if "/" in folder else folder
            folder_jobs[top_folder].append(job.name)

        return [
            {"name": folder, "jobs": jobs, "reason": "folder structure"}
            for folder, jobs in folder_jobs.items()
            if len(jobs) >= 2 and folder != "default"
        ]

    def _detect_by_target_schema(self) -> list[dict]:
        """Detect domains from target database schemas in tDBOutput components."""
        schema_jobs = defaultdict(list)
        for job in self.project.jobs:
            for comp in job.components:
                if comp.is_sink and comp.db_schema:
                    schema = comp.db_schema.strip('"').strip("'").lower()
                    if schema and job.name not in schema_jobs[schema]:
                        schema_jobs[schema].append(job.name)

        return [
            {"name": schema, "jobs": jobs, "reason": "target schema"}
            for schema, jobs in schema_jobs.items()
            if len(jobs) >= 2
        ]

    def _detect_by_naming(self) -> list[dict]:
        """Detect domains from job naming conventions (prefixes)."""
        prefix_jobs = defaultdict(list)
        for job in self.project.jobs:
            # Try to extract a prefix like MARKETING_, FINANCE_, etc.
            match = re.match(r"^([A-Z][A-Z_]+?)_", job.name)
            if match:
                prefix = match.group(1).lower()
                prefix_jobs[prefix].append(job.name)

        return [
            {"name": prefix, "jobs": jobs, "reason": "naming convention"}
            for prefix, jobs in prefix_jobs.items()
            if len(jobs) >= 2
        ]

    def _merge_detections(self, *detections: list[dict]) -> list[dict]:
        """Merge domain detections, preferring those with the most evidence."""
        all_domains = {}
        for detection in detections:
            for domain in detection:
                name = domain["name"]
                if name in all_domains:
                    existing = all_domains[name]
                    existing["jobs"] = list(set(existing["jobs"] + domain["jobs"]))
                    existing["reason"] += f" + {domain['reason']}"
                else:
                    all_domains[name] = domain
        return list(all_domains.values())

    def _detect_cross_domain_deps(self, domains: list[dict]) -> list[tuple[str, str]]:
        """Find cross-domain job dependencies."""
        job_to_domain = {}
        for domain in domains:
            for job_name in domain["jobs"]:
                job_to_domain[job_name] = domain["name"]

        cross_deps = []
        for job in self.project.jobs:
            if job.name not in job_to_domain:
                continue
            for called in job.called_jobs:
                if called in job_to_domain and job_to_domain[called] != job_to_domain[job.name]:
                    cross_deps.append((job_to_domain[job.name], job_to_domain[called]))

        return list(set(cross_deps))
