"""Pydantic models for cost comparison."""

from __future__ import annotations

from pydantic import BaseModel


class TalendCostEstimate(BaseModel):
    """Estimated annual Talend costs."""
    license_tier: str = "Cloud Data Integration"
    license_annual: float = 50_000.0
    infrastructure_monthly: float = 2_000.0
    maintenance_fte_pct: float = 0.10  # % of a full-time admin
    fte_annual_salary: float = 120_000.0

    @property
    def maintenance_annual(self) -> float:
        return self.maintenance_fte_pct * self.fte_annual_salary

    @property
    def infrastructure_annual(self) -> float:
        return self.infrastructure_monthly * 12

    @property
    def total_annual(self) -> float:
        return self.license_annual + self.infrastructure_annual + self.maintenance_annual


class DbtCloudCostEstimate(BaseModel):
    """Estimated annual dbt Cloud costs."""
    tier: str = "team"
    seats: int = 5
    seat_cost_monthly: float = 100.0
    models_run_monthly: int = 10_000
    cost_per_model_run: float = 0.01  # Simplified

    @property
    def seat_cost_annual(self) -> float:
        return self.seats * self.seat_cost_monthly * 12

    @property
    def run_cost_annual(self) -> float:
        return self.models_run_monthly * self.cost_per_model_run * 12

    @property
    def total_annual(self) -> float:
        return self.seat_cost_annual + self.run_cost_annual


class WarehouseCostEstimate(BaseModel):
    """Estimated annual warehouse compute/storage costs."""
    platform: str = "databricks"
    compute_hours_monthly: float = 100.0
    cost_per_compute_hour: float = 2.0  # DBUs, credits, slots
    storage_tb: float = 1.0
    cost_per_tb_monthly: float = 23.0  # Average cloud storage

    @property
    def compute_annual(self) -> float:
        return self.compute_hours_monthly * self.cost_per_compute_hour * 12

    @property
    def storage_annual(self) -> float:
        return self.storage_tb * self.cost_per_tb_monthly * 12

    @property
    def total_annual(self) -> float:
        return self.compute_annual + self.storage_annual


class MigrationEffortEstimate(BaseModel):
    """Estimated migration effort."""
    total_jobs: int = 0
    simple_jobs: int = 0
    complex_jobs: int = 0
    hours_per_simple: float = 2.0
    hours_per_complex: float = 8.0

    @property
    def total_hours(self) -> float:
        return (self.simple_jobs * self.hours_per_simple) + (self.complex_jobs * self.hours_per_complex)

    @property
    def total_days(self) -> float:
        return self.total_hours / 8.0


class CostComparison(BaseModel):
    """Side-by-side cost comparison."""
    talend: TalendCostEstimate
    dbt_cloud: DbtCloudCostEstimate
    warehouse: WarehouseCostEstimate
    migration: MigrationEffortEstimate

    @property
    def current_annual(self) -> float:
        return self.talend.total_annual

    @property
    def proposed_annual(self) -> float:
        return self.dbt_cloud.total_annual + self.warehouse.total_annual

    @property
    def annual_savings(self) -> float:
        return self.current_annual - self.proposed_annual

    @property
    def savings_percentage(self) -> float:
        if self.current_annual == 0:
            return 0.0
        return (self.annual_savings / self.current_annual) * 100

    @property
    def migration_cost(self) -> float:
        """Migration cost assuming $150/hr consulting rate."""
        return self.migration.total_hours * 150.0

    @property
    def payback_months(self) -> float:
        if self.annual_savings <= 0:
            return float("inf")
        monthly_savings = self.annual_savings / 12
        return self.migration_cost / monthly_savings
