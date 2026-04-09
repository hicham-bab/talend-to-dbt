"""Run dbt parse to validate the generated project."""

from __future__ import annotations

import logging
import shutil
import subprocess
from pathlib import Path

logger = logging.getLogger(__name__)


class ValidationResult:
    def __init__(self, success: bool, output: str, errors: list[str]):
        self.success = success
        self.output = output
        self.errors = errors

    def __bool__(self) -> bool:
        return self.success


class ValidationRunner:
    def __init__(self, project_dir: Path):
        self.project_dir = Path(project_dir)

    def run_parse(self) -> ValidationResult:
        """Run `dbt parse` and return structured results."""
        dbt_bin = shutil.which("dbt")
        if not dbt_bin:
            return ValidationResult(
                success=False,
                output="",
                errors=["dbt not found in PATH — skipping validation"],
            )

        result = subprocess.run(
            [dbt_bin, "parse", "--profiles-dir", str(self.project_dir)],
            cwd=str(self.project_dir),
            capture_output=True,
            text=True,
            timeout=120,
        )

        success = result.returncode == 0
        output = result.stdout + result.stderr

        errors = []
        if not success:
            for line in output.splitlines():
                if "error" in line.lower() or "Error" in line:
                    errors.append(line.strip())

        if success:
            logger.info(f"dbt parse succeeded for {self.project_dir}")
        else:
            logger.warning(f"dbt parse failed: {errors[:3]}")

        return ValidationResult(success=success, output=output, errors=errors)
