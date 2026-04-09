"""Platform configuration models."""

from __future__ import annotations

from enum import Enum
from pydantic import BaseModel


class DataPlatform(str, Enum):
    DATABRICKS = "databricks"
    SNOWFLAKE = "snowflake"
    BIGQUERY = "bigquery"
    REDSHIFT = "redshift"
    POSTGRES = "postgres"


class PlatformConfig(BaseModel):
    """Configuration for the target data platform."""
    platform: DataPlatform
    host: str = ""
    catalog: str = ""
    schema_name: str = "public"
    database: str = ""
    warehouse: str = ""
    project: str = ""  # BigQuery project
    threads: int = 4

    # Connection credentials (populated from Talend context or user input)
    user: str = ""
    password: str = ""
    token: str = ""  # Databricks PAT
    http_path: str = ""  # Databricks SQL warehouse
