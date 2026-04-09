"""CLI entry point: talend-to-dbt migrate --input ./talend_export --output ./dbt_project"""

from __future__ import annotations

import asyncio
import logging
import os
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
    help="Migrate Talend ETL jobs to dbt projects.",
    add_completion=False,
)
console = Console()
logging.basicConfig(level=logging.WARNING)


@app.command()
def main(
    input_dir: Path = typer.Option(
        ..., "--input", "-i", help="Path to Talend project export directory"
    ),
    output: Path = typer.Option(
        Path("./dbt_project"), "--output", "-o", help="Output directory for dbt project"
    ),
    platform: str = typer.Option(
        "databricks", "--platform", "-p",
        help="Target data platform (databricks, snowflake, bigquery, redshift, postgres)"
    ),
    project_name: Optional[str] = typer.Option(
        None, "--project-name", help="dbt project name"
    ),
    api_key: Optional[str] = typer.Option(
        None, "--api-key", help="Anthropic API key for Claude-powered generation"
    ),
    model: str = typer.Option(
        "claude-sonnet-4-6", "--model", help="Claude model to use"
    ),
    mesh: Optional[bool] = typer.Option(
        None, "--mesh/--no-mesh", help="Force Mesh mode (auto-detect if not specified)"
    ),
    cost_report: bool = typer.Option(
        True, "--cost-report/--no-cost-report", help="Generate cost comparison report"
    ),
    agent: bool = typer.Option(
        False, "--agent", help="Agent mode: generate rule-based + output tasks for Claude Code session"
    ),
    validate: bool = typer.Option(
        True, "--validate/--no-validate", help="Run dbt parse after generation"
    ),
    verbose: bool = typer.Option(
        False, "--verbose", "-v", help="Verbose logging"
    ),
):
    """Migrate a Talend project to a dbt project."""
    if verbose:
        logging.getLogger().setLevel(logging.INFO)

    key = api_key or os.environ.get("ANTHROPIC_API_KEY", "")
    if agent:
        key = ""  # Agent mode: rule-based + tasks output for parent session
    elif not key:
        console.print("[yellow]No API key set.[/yellow] Using rule-based generation (no Claude).")
        console.print("Set ANTHROPIC_API_KEY or use --api-key for Claude-powered output.\n")

    # Resolve platform
    try:
        data_platform = DataPlatform(platform.lower())
    except ValueError:
        console.print(f"[red]Error:[/red] Unknown platform '{platform}'")
        console.print(f"Supported: {', '.join(p.value for p in DataPlatform)}")
        raise typer.Exit(1)

    platform_config = PlatformConfig(platform=data_platform)
    adapter = get_adapter(platform_config)

    console.rule("[bold blue]talend-to-dbt[/bold blue]")
    console.print(f"Input:    {input_dir}")
    console.print(f"Output:   {output}")
    console.print(f"Platform: {platform}")
    mode_str = "Agent (rule-based + tasks for Claude Code)" if agent else ("Claude-powered" if key else "Rule-based")
    console.print(f"Mode:     {mode_str}")
    console.print()

    with Progress(
        SpinnerColumn(),
        TextColumn("[progress.description]{task.description}"),
        console=console,
    ) as progress:
        # Phase 1: Parse Talend project
        task = progress.add_task("Scanning Talend project...", total=None)
        talend_project = scan_talend_project(input_dir)
        console.print(
            f"  [green]OK[/green] {len(talend_project.jobs)} jobs, "
            f"{talend_project.total_components} components"
        )
        progress.remove_task(task)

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

        # Phase 3b: Mesh detection (optional)
        if mesh is None:
            task = progress.add_task("Analyzing for dbt Mesh...", total=None)
            detector = MeshDetector(talend_project, graph)
            mesh_result = detector.detect()
            if mesh_result["recommend_mesh"]:
                console.print(
                    f"  [cyan]Mesh recommended[/cyan] ({mesh_result['confidence']:.0%}) — "
                    f"domains: {[d['name'] for d in mesh_result['domains']]}"
                )
                console.print("  Use --mesh to enable, or --no-mesh to skip")
            else:
                console.print(f"  [dim]Single project recommended[/dim]")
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
        api_key=key,
        project_name=project_name,
        model=model,
        agent_mode=agent,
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


if __name__ == "__main__":
    app()
