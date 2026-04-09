"""CLI entry point: talend-to-dbt export.zip --platform snowflake"""

from __future__ import annotations

import asyncio
import logging
import shutil
import tempfile
import zipfile
from pathlib import Path
from typing import Optional

import typer
from rich.console import Console
from rich.progress import Progress, SpinnerColumn, TextColumn

from .cost.comparator import estimate_from_project, generate_report
from .extraction.project_scanner import scan_talend_project
from .graph.classifier import LayerClassifier
from .graph.lineage_builder import LineageBuilder
from .graph.mesh_detector import MeshDetector
from .output.scaffolder import ProjectScaffolder
from .output.validator import ValidationRunner
from .platform.adapter import get_adapter
from .platform.models import DataPlatform, PlatformConfig

app = typer.Typer(
    name="talend-to-dbt",
    help="Migrate Talend ETL jobs to dbt projects. Accepts a .zip export or a directory.",
    add_completion=False,
)
console = Console()
logging.basicConfig(level=logging.WARNING)


def _resolve_input(input_path: Path) -> tuple[Path, Optional[Path]]:
    """Resolve input: if ZIP, extract to temp dir and return (extracted_dir, temp_dir).
    If directory, return (dir, None)."""
    if input_path.is_file() and input_path.suffix.lower() == ".zip":
        tmp_dir = Path(tempfile.mkdtemp(prefix="talend_"))
        with zipfile.ZipFile(input_path) as zf:
            zf.extractall(tmp_dir)
        # Find the actual project root (may be nested in the ZIP)
        item_files = list(tmp_dir.rglob("*.item"))
        if not item_files:
            shutil.rmtree(tmp_dir)
            console.print("[red]Error:[/red] No .item files found in ZIP")
            raise typer.Exit(1)
        # Use the parent of the first .item file's grandparent as project root
        # e.g., tmp/project/process/job.item → tmp/project
        root = item_files[0].parent
        while root.parent != tmp_dir and root.parent != root:
            root = root.parent
        return root, tmp_dir
    elif input_path.is_dir():
        return input_path, None
    else:
        console.print(f"[red]Error:[/red] {input_path} is not a .zip file or directory")
        raise typer.Exit(1)


@app.command()
def main(
    input_path: Path = typer.Argument(
        ..., help="Talend export .zip file or project directory"
    ),
    output: Path = typer.Option(
        Path("./dbt_project"), "--output", "-o", help="Output directory for dbt project"
    ),
    platform: str = typer.Option(
        "snowflake", "--platform", "-p",
        help="Target platform: snowflake, bigquery, databricks, redshift, postgres"
    ),
    project_name: Optional[str] = typer.Option(
        None, "--project-name", help="dbt project name (default: derived from input)"
    ),
    mesh: Optional[bool] = typer.Option(
        None, "--mesh/--no-mesh", help="Force Mesh mode (auto-detect if not specified)"
    ),
    cost_report: bool = typer.Option(
        True, "--cost-report/--no-cost-report", help="Generate cost comparison report"
    ),
    validate: bool = typer.Option(
        True, "--validate/--no-validate", help="Run dbt parse after generation"
    ),
    verbose: bool = typer.Option(
        False, "--verbose", "-v", help="Verbose logging"
    ),
):
    """Migrate a Talend project to a dbt project.

    Accepts a .zip export from Talend Studio or a project directory containing .item files.
    Generates Fusion-conformant dbt models for Snowflake, BigQuery, or other platforms.

    Examples:
        talend-to-dbt export.zip --platform snowflake
        talend-to-dbt ./talend_project --platform bigquery -o ./my_dbt_project
    """
    if verbose:
        logging.getLogger().setLevel(logging.INFO)

    # Resolve platform
    try:
        data_platform = DataPlatform(platform.lower())
    except ValueError:
        console.print(f"[red]Error:[/red] Unknown platform '{platform}'")
        console.print(f"Supported: {', '.join(p.value for p in DataPlatform)}")
        raise typer.Exit(1)

    platform_config = PlatformConfig(platform=data_platform)
    adapter = get_adapter(platform_config)

    # Resolve input (ZIP or directory)
    project_dir, tmp_dir = _resolve_input(input_path)

    console.rule("[bold blue]talend-to-dbt[/bold blue]")
    console.print(f"Input:    {input_path}")
    console.print(f"Output:   {output}")
    console.print(f"Platform: {platform}")
    console.print()

    try:
        with Progress(
            SpinnerColumn(),
            TextColumn("[progress.description]{task.description}"),
            console=console,
        ) as progress:
            # Phase 1: Parse Talend project
            task = progress.add_task("Scanning Talend project...", total=None)
            talend_project = scan_talend_project(project_dir)
            console.print(
                f"  [green]OK[/green] {len(talend_project.jobs)} jobs, "
                f"{talend_project.total_components} components"
            )
            progress.remove_task(task)

            if not talend_project.jobs:
                console.print("[red]Error:[/red] No Talend jobs found in input")
                raise typer.Exit(1)

            # Phase 2: Build lineage graph
            task = progress.add_task("Building lineage graph...", total=None)
            builder = LineageBuilder(talend_project)
            graph = builder.build()
            console.print(
                f"  [green]OK[/green] Graph: {graph.number_of_nodes()} nodes, "
                f"{graph.number_of_edges()} edges"
            )
            if builder.cycles_removed:
                console.print(f"  [yellow]![/yellow] {len(builder.cycles_removed)} cycle(s) removed")
            progress.remove_task(task)

            # Phase 3: Classify layers
            task = progress.add_task("Classifying layers...", total=None)
            classifier = LayerClassifier(graph, talend_project)
            dag = classifier.classify()
            sources = len(dag.sources())
            non_sources = len(dag.non_sources())
            console.print(
                f"  [green]OK[/green] {sources} sources, {non_sources} models to generate"
            )
            progress.remove_task(task)

            # Phase 3b: Mesh detection
            if mesh is None:
                task = progress.add_task("Analyzing for dbt Mesh...", total=None)
                detector = MeshDetector(talend_project, graph)
                mesh_result = detector.detect()
                if mesh_result["recommend_mesh"]:
                    console.print(
                        f"  [cyan]Mesh recommended[/cyan] ({mesh_result['confidence']:.0%}) -- "
                        f"domains: {[d['name'] for d in mesh_result['domains']]}"
                    )
                    console.print("  Use --mesh to enable, or --no-mesh to skip")
                else:
                    console.print("  [dim]Single project recommended[/dim]")
                progress.remove_task(task)

        # Phase 4: Generate dbt project
        console.rule("[bold blue]Generating dbt models[/bold blue]")

        def on_progress(msg: str):
            console.print(f"  {msg}")

        scaffolder = ProjectScaffolder(
            dag=dag,
            project=talend_project,
            output_dir=output,
            adapter=adapter,
            project_name=project_name,
        )

        asyncio.run(scaffolder.scaffold(progress_cb=on_progress))

        # Phase 5: Validate
        if validate:
            console.rule("[bold blue]Validation[/bold blue]")
            validator = ValidationRunner(output)
            result = validator.run_parse()
            if result.success:
                console.print("  [green]OK[/green] dbt parse succeeded")
            else:
                console.print("  [yellow]![/yellow] dbt parse failed:")
                for err in result.errors[:5]:
                    console.print(f"    {err}")

        # Phase 6: Cost report
        if cost_report:
            console.rule("[bold blue]Cost Comparison[/bold blue]")
            comparison = estimate_from_project(talend_project, platform=platform)
            report = generate_report(comparison)

            report_path = output / "COST_COMPARISON.md"
            report_path.write_text(report)
            console.print(f"  Report written to {report_path}")
            console.print(f"  Current (Talend): ${comparison.current_annual:,.0f}/yr")
            console.print(f"  Proposed (dbt):   ${comparison.proposed_annual:,.0f}/yr")
            if comparison.annual_savings > 0:
                console.print(
                    f"  [green]Savings: ${comparison.annual_savings:,.0f}/yr "
                    f"({comparison.savings_percentage:.0f}%)[/green]"
                )
                console.print(f"  Payback: {comparison.payback_months:.1f} months")

        console.rule()
        console.print(f"[bold green]Done![/bold green] Project written to [cyan]{output}[/cyan]")

    finally:
        # Clean up temp directory if we extracted a ZIP
        if tmp_dir and tmp_dir.exists():
            shutil.rmtree(tmp_dir, ignore_errors=True)


if __name__ == "__main__":
    app()
