"""Cost comparison calculator and report generator."""

from __future__ import annotations

from ..extraction.models import TalendComponentType, TalendProject
from .models import (
    CostComparison,
    DbtCloudCostEstimate,
    MigrationEffortEstimate,
    TalendCostEstimate,
    WarehouseCostEstimate,
)

# Default compute costs per platform ($/hour)
_PLATFORM_COMPUTE_COSTS = {
    "databricks": 2.50,  # per DBU-hour, rough average
    "snowflake": 3.00,   # per credit
    "bigquery": 5.00,    # per slot-hour
    "redshift": 1.50,    # per node-hour
    "postgres": 0.50,    # self-managed
}

# Talend license tiers (approximate annual costs)
_TALEND_TIERS = {
    "open_studio": 0,
    "cloud_data_integration": 50_000,
    "big_data": 100_000,
    "data_fabric": 170_000,
}


def estimate_from_project(
    project: TalendProject,
    platform: str = "databricks",
    talend_tier: str = "cloud_data_integration",
    dbt_cloud_tier: str = "team",
    seats: int = 5,
    infra_monthly: float = 2_000.0,
    storage_tb: float = 1.0,
) -> CostComparison:
    """Generate a cost comparison from a parsed Talend project."""

    # Classify jobs by complexity
    simple = 0
    complex_ = 0
    for job in project.jobs:
        has_tmap = any(
            c.component_type == TalendComponentType.TMAP for c in job.components
        )
        has_many_components = len(job.components) > 5
        if has_tmap or has_many_components:
            complex_ += 1
        else:
            simple += 1

    # Estimate model runs (each job ≈ 1-3 dbt models)
    avg_models_per_job = 2
    total_models = len(project.jobs) * avg_models_per_job
    # Assume 2 runs per day (dev + prod)
    models_run_monthly = total_models * 2 * 30

    # Estimate compute hours based on component count
    # Rough: 1 minute per model run × 2 runs/day × 30 days ÷ 60
    compute_hours = (total_models * 2 * 30) / 60

    talend = TalendCostEstimate(
        license_tier=talend_tier,
        license_annual=_TALEND_TIERS.get(talend_tier, 50_000),
        infrastructure_monthly=infra_monthly,
    )

    dbt_cloud = DbtCloudCostEstimate(
        tier=dbt_cloud_tier,
        seats=seats,
        models_run_monthly=models_run_monthly,
    )

    warehouse = WarehouseCostEstimate(
        platform=platform,
        compute_hours_monthly=compute_hours,
        cost_per_compute_hour=_PLATFORM_COMPUTE_COSTS.get(platform, 2.0),
        storage_tb=storage_tb,
    )

    migration = MigrationEffortEstimate(
        total_jobs=len(project.jobs),
        simple_jobs=simple,
        complex_jobs=complex_,
    )

    return CostComparison(
        talend=talend,
        dbt_cloud=dbt_cloud,
        warehouse=warehouse,
        migration=migration,
    )


def generate_report(comparison: CostComparison) -> str:
    """Generate a Markdown cost comparison report."""
    c = comparison
    lines = [
        "# Talend → dbt Migration: Cost Comparison",
        "",
        "## Current State: Talend",
        "",
        f"| Item | Annual Cost |",
        f"|------|-----------|",
        f"| License ({c.talend.license_tier}) | ${c.talend.license_annual:,.0f} |",
        f"| Infrastructure | ${c.talend.infrastructure_annual:,.0f} |",
        f"| Maintenance ({c.talend.maintenance_fte_pct:.0%} FTE) | ${c.talend.maintenance_annual:,.0f} |",
        f"| **Total** | **${c.talend.total_annual:,.0f}** |",
        "",
        "## Proposed State: dbt Cloud + Warehouse",
        "",
        "### dbt Cloud",
        "",
        f"| Item | Annual Cost |",
        f"|------|-----------|",
        f"| Seats ({c.dbt_cloud.seats} × ${c.dbt_cloud.seat_cost_monthly:.0f}/mo) | ${c.dbt_cloud.seat_cost_annual:,.0f} |",
        f"| Model runs ({c.dbt_cloud.models_run_monthly:,}/mo) | ${c.dbt_cloud.run_cost_annual:,.0f} |",
        f"| **Subtotal** | **${c.dbt_cloud.total_annual:,.0f}** |",
        "",
        "### Warehouse Compute ({})".format(c.warehouse.platform),
        "",
        f"| Item | Annual Cost |",
        f"|------|-----------|",
        f"| Compute ({c.warehouse.compute_hours_monthly:.0f} hrs/mo × ${c.warehouse.cost_per_compute_hour:.2f}) | ${c.warehouse.compute_annual:,.0f} |",
        f"| Storage ({c.warehouse.storage_tb:.1f} TB) | ${c.warehouse.storage_annual:,.0f} |",
        f"| **Subtotal** | **${c.warehouse.total_annual:,.0f}** |",
        "",
        "## Comparison",
        "",
        f"| | Annual Cost |",
        f"|------|-----------|",
        f"| Current (Talend) | ${c.current_annual:,.0f} |",
        f"| Proposed (dbt + Warehouse) | ${c.proposed_annual:,.0f} |",
        f"| **Annual Savings** | **${c.annual_savings:,.0f} ({c.savings_percentage:.0f}%)** |",
        "",
        "## Migration Effort",
        "",
        f"| Metric | Value |",
        f"|--------|-------|",
        f"| Total Talend jobs | {c.migration.total_jobs} |",
        f"| Simple jobs (< 5 components) | {c.migration.simple_jobs} |",
        f"| Complex jobs (tMap, 5+ components) | {c.migration.complex_jobs} |",
        f"| Estimated effort | {c.migration.total_hours:.0f} hours ({c.migration.total_days:.0f} days) |",
        f"| Estimated migration cost (@$150/hr) | ${c.migration_cost:,.0f} |",
    ]

    if c.annual_savings > 0:
        lines.extend([
            f"| **Payback period** | **{c.payback_months:.1f} months** |",
        ])
    else:
        lines.extend([
            f"| Payback period | N/A (no cost savings) |",
        ])

    lines.extend([
        "",
        "---",
        "*Estimates based on published pricing and project analysis. Actual costs may vary.*",
    ])

    return "\n".join(lines)
