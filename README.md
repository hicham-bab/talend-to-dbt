# talend-to-dbt

**Automated migration agent that converts Talend ETL jobs into production-ready dbt projects.**

Parses Talend XML exports, builds dependency lineage, classifies components into dbt layers, translates Talend expressions to SQL, adapts to your target data platform, and generates a cost comparison report to justify the migration.

---

## What It Does

```
Talend Export (.zip / .item files)
        │
        ▼
┌─────────────────────┐
│   1. Parse XML       │  Extract components, schemas, connections, context variables
│   2. Build Lineage   │  networkx DAG from data flows + tRunJob cross-job deps
│   3. Classify Layers │  source → staging → intermediate → mart (with confidence scores)
│   4. Generate SQL    │  Translate tMap expressions, filters, aggregations to dbt SQL
│   5. Scaffold Project│  dbt_project.yml, profiles.yml, sources.yml, schema.yml, tests
│   6. Cost Report     │  Talend licensing vs dbt Cloud + warehouse TCO comparison
└─────────────────────┘
        │
        ▼
Complete dbt Project (Databricks / Snowflake / BigQuery / Redshift / Postgres)
```

### Key Features

- **Talend XML Parser** — Reads `.item` files and extracts components (tMap, tFilterRow, tAggregateRow, tJoin, tUniqRow, tDBInput/Output), schemas, data flow connections, and context variables
- **Expression Translation** — Converts Talend expressions to SQL: `StringHandling.TRIM()` → `TRIM()`, `StringHandling.DOWNCASE()` → `LOWER()`, `.equals("value")` → `= 'value'`, string concatenation `+` → `||`
- **tMap Join Translation** — Multi-input tMap with lookups becomes proper CTE-based SQL with `LEFT JOIN` / `INNER JOIN`
- **Layer Classification** — Rule-based classifier with confidence scores assigns each component to source/staging/intermediate/mart based on component type + topology
- **dbt Mesh Detection** — Analyzes folder structure, target schemas, and naming conventions to recommend multi-project Mesh structure with `dependencies.yml` and contract enforcement
- **Platform Adapters** — Generates platform-specific SQL dialect, type mappings, and `profiles.yml` for Databricks, Snowflake, BigQuery, Redshift, and PostgreSQL
- **Cost Comparator** — Estimates annual TCO for Talend (license + infra + maintenance) vs dbt Cloud + warehouse, with migration effort and payback period
- **Dual Generation Mode** — Rule-based (no API key needed) or Claude-powered (richer tMap translation and schema documentation)
- **Web UI** — React + ReactFlow lineage visualization with drag-and-drop upload, SSE progress streaming, and cost dashboard

---

## Quick Start

### Installation

```bash
git clone https://github.com/hicham-bab/talend-to-dbt.git
cd talend-to-dbt
pip install -e .
```

### CLI Usage

```bash
# Basic migration (rule-based, no API key needed)
talend-to-dbt --input ./my_talend_export --output ./my_dbt_project --platform databricks

# With Claude-powered generation (richer SQL + documentation)
export ANTHROPIC_API_KEY=sk-ant-...
talend-to-dbt --input ./my_talend_export --output ./my_dbt_project --platform snowflake

# All options
talend-to-dbt \
  --input ./talend_export \
  --output ./dbt_project \
  --platform databricks \
  --project-name my_analytics \
  --model claude-sonnet-4-6 \
  --mesh / --no-mesh \
  --cost-report / --no-cost-report \
  --validate / --no-validate \
  --verbose
```

### Web UI

```bash
# Install API dependencies
pip install -e ".[api]"

# Start backend
uvicorn talend_to_dbt.api.server:app --reload --port 8000

# Start frontend (separate terminal)
cd frontend
npm install
npm run dev
```

Open `http://localhost:5173` — upload a Talend `.zip` export, select your platform, and watch the migration happen in real time.

### Run with Demo Fixtures

```bash
# Quick test with included e-commerce demo (3 Talend jobs)
talend-to-dbt --input ./demo/ecommerce --output ./test_output --platform databricks
```

---

## How It Works

### Phase 1: Parsing

The agent scans a Talend export directory for `.item` XML files. Each file represents a Talend job containing:
- **Components** — tDBInput, tMap, tFilterRow, tAggregateRow, tJoin, tUniqRow, tDBOutput, etc.
- **Connections** — Data flow links (FLOW, MAIN, LOOKUP) between components
- **Schemas** — Column definitions with types, nullability, and keys
- **Context Variables** — Job parameters (database connections, credentials)

### Phase 2: Lineage Graph

A networkx directed graph is built from:
1. **Intra-job edges** — Data flow connections within each job
2. **Cross-job edges** — tRunJob references between jobs
3. **Passthrough collapsing** — tSortRow and tLogRow are absorbed into parent components
4. **Cycle removal** — Detected and removed to ensure valid DAG

### Phase 3: Layer Classification

Each component is classified into a dbt layer using a rule-based system with confidence scores:

| Talend Component | Default Layer | Confidence | Rationale |
|-----------------|---------------|------------|-----------|
| tDBInput / tFileInput | source | 95% | Raw data extraction |
| tMap (single input) | staging | 83% | Column rename/cast |
| tMap (with lookups) | intermediate | 85% | Join logic |
| tFilterRow | staging | 75% | Row filtering |
| tAggregateRow | mart | 82% | Aggregation |
| tUniqRow | staging | 80% | Deduplication |
| tDBOutput | mart | 92% | Write target = final model |

Additional heuristics: topology (fan-in/fan-out), table name prefixes (`raw_`, `stg_`, `fct_`, `dim_`), and tMap output table names.

### Phase 4: SQL Generation

**Rule-based mode** (default — no API key needed):
- tDBInput → `{{ source('schema', 'table') }}`
- tMap → CTE with translated column expressions and JOINs
- tFilterRow → `WHERE` clause with condition translation
- tAggregateRow → `GROUP BY` with aggregate functions
- tUniqRow → `ROW_NUMBER() OVER (PARTITION BY ...) = 1`
- tDBOutput → Passthrough `{{ ref('upstream') }}`

**Claude-powered mode** (with `ANTHROPIC_API_KEY`):
- System prompt teaches Claude Talend expression syntax
- Retry with validation (sqlglot parse) on failure
- Falls back to `-- REVIEW NEEDED` header after 2 failures

### Phase 5: Platform Adaptation

Generated SQL is platform-neutral, then post-processed:

| | Databricks | Snowflake | BigQuery | Redshift |
|---|---|---|---|---|
| String | `STRING` | `VARCHAR` | `STRING` | `VARCHAR(256)` |
| Integer | `INT` | `INTEGER` | `INT64` | `INTEGER` |
| Decimal | `DECIMAL(18,2)` | `NUMBER(18,2)` | `NUMERIC` | `DECIMAL(18,2)` |
| Cast syntax | `cast()` only | `::` OK | `cast()` | `::` OK |
| Profile type | `dbt-databricks` | `dbt-snowflake` | `dbt-bigquery` | `dbt-redshift` |

### Phase 6: dbt Mesh (Optional)

When `--mesh` is enabled (or auto-detected), the agent:
1. Detects domain boundaries from job folders, target schemas, and naming conventions
2. Creates separate dbt projects per domain
3. Adds `access: public` + `contract: enforced: true` on cross-domain models
4. Generates `dependencies.yml` for consumer projects
5. Rewrites refs to `{{ ref('project_name', 'model_name') }}` syntax

---

## Cost Comparator

The agent includes a built-in cost comparison calculator that estimates annual TCO for both Talend and dbt.

### What It Calculates

**Current State (Talend):**
| Item | Default | Source |
|------|---------|--------|
| License | $50,000/yr | Based on tier (Open Studio: $0, Cloud DI: $50K, Big Data: $100K, Data Fabric: $170K) |
| Infrastructure | $24,000/yr | Monthly server/VM costs × 12 |
| Maintenance | $12,000/yr | Admin FTE % × annual salary |

**Proposed State (dbt Cloud + Warehouse):**
| Item | Calculation |
|------|------------|
| dbt Cloud seats | seats × $100/mo × 12 |
| Model runs | models × runs/day × 30 × $0.01 |
| Warehouse compute | hours/mo × platform rate × 12 |
| Warehouse storage | TB × $23/mo × 12 |

**Migration Effort:**
| Metric | Formula |
|--------|---------|
| Simple jobs (< 5 components) | count × 2 hours |
| Complex jobs (tMap, 5+ components) | count × 8 hours |
| Migration cost | total hours × $150/hr |
| Payback period | migration cost ÷ monthly savings |

### CLI Output

```
─────────────────────────────── Cost Comparison ────────────────────────────────
  Report written to test_output/COST_COMPARISON.md
  Current (Talend): $86,000/yr
  Proposed (dbt):   $6,535/yr
  Savings: $79,465/yr (92%)
  Payback: 0.4 months
```

### Customizing Cost Inputs

The cost calculator uses sensible defaults but can be customized programmatically:

```python
from talend_to_dbt.cost.comparator import estimate_from_project

comparison = estimate_from_project(
    project,
    platform="snowflake",
    talend_tier="data_fabric",      # open_studio, cloud_data_integration, big_data, data_fabric
    dbt_cloud_tier="enterprise",
    seats=15,
    infra_monthly=5_000.0,
    storage_tb=10.0,
)
```

### API Endpoint

```
GET /api/cost?platform=databricks
```

Returns JSON with `current_annual`, `proposed_annual`, `annual_savings`, `savings_percentage`, `payback_months`, `migration_hours`, `migration_days`.

---

## Project Structure

```
talend-to-dbt/
├── src/talend_to_dbt/
│   ├── cli.py                          # Typer CLI (main entry point)
│   ├── extraction/                     # Talend XML parsing
│   │   ├── models.py                   # Pydantic models (TalendProject, TalendJob, TalendComponent, ...)
│   │   ├── xml_parser.py               # .item XML parser
│   │   ├── schema_parser.py            # Column schema extraction + type mapping
│   │   ├── context_parser.py           # Context variables + DB connection extraction
│   │   └── project_scanner.py          # Directory scanner for Talend exports
│   ├── graph/                          # Lineage + classification
│   │   ├── models.py                   # ClassifiedNode, ClassifiedDAG
│   │   ├── lineage_builder.py          # networkx DAG builder
│   │   ├── classifier.py              # Layer classification with confidence scores
│   │   └── mesh_detector.py            # Domain boundary detection for dbt Mesh
│   ├── generation/                     # SQL generation
│   │   ├── prompts.py                  # Claude prompt templates
│   │   ├── component_mapper.py         # Deterministic Talend → SQL templates
│   │   ├── context_builder.py          # Per-model context assembly
│   │   ├── claude_rewriter.py          # Claude-powered SQL generation
│   │   ├── claude_schema.py            # Claude-powered schema.yml generation
│   │   └── rule_based_rewriter.py      # Fallback (no API key)
│   ├── platform/                       # Platform adapters
│   │   ├── adapter.py                  # Abstract base + factory
│   │   ├── databricks.py / snowflake.py / bigquery.py / redshift.py / postgres.py
│   │   └── models.py                   # PlatformConfig, DataPlatform enum
│   ├── output/                         # Project scaffolding
│   │   ├── scaffolder.py              # Async dbt project writer
│   │   ├── mesh_scaffolder.py          # Multi-project Mesh writer
│   │   ├── validator.py               # dbt parse validation
│   │   └── templates/                  # Jinja2 templates
│   ├── cost/                           # Cost comparison
│   │   ├── models.py                   # CostEstimate, CostComparison
│   │   └── comparator.py              # Calculator + Markdown report generator
│   └── api/                           # Web API
│       ├── server.py                   # FastAPI app
│       └── routes.py                   # SSE streaming endpoints
├── frontend/                          # React + ReactFlow UI
├── tests/                             # 34 pytest tests
├── demo/ecommerce/                    # Sample Talend export (3 jobs)
└── pyproject.toml
```

---

## Supported Talend Components

| Component | Translation | Status |
|-----------|------------|--------|
| tDBInput / tPostgresqlInput / tMysqlInput / tOracleInput | `{{ source() }}` reference | Done |
| tFileInputDelimited | `{{ source() }}` or seed | Done |
| tMap (single input) | CTE with column mappings + expression translation | Done |
| tMap (multi-input, joins) | CTE with LEFT/INNER JOIN | Done |
| tFilterRow | `WHERE` clause | Done |
| tAggregateRow | `GROUP BY` + aggregate functions | Done |
| tUniqRow | `ROW_NUMBER() OVER (PARTITION BY ...) = 1` | Done |
| tJoin | SQL JOIN | Done |
| tUnite | `UNION ALL` | Done |
| tDBOutput / tPostgresqlOutput | Mart model (passthrough from upstream) | Done |
| tRunJob | Cross-model `ref()` dependency | Done |
| tSortRow / tLogRow | Collapsed (absorbed into parent) | Done |

### Talend Expression Translation

| Talend Expression | SQL Output |
|-------------------|------------|
| `StringHandling.TRIM(row1.name)` | `TRIM(name)` |
| `StringHandling.DOWNCASE(row1.email)` | `LOWER(email)` |
| `StringHandling.UPCASE(row1.code)` | `UPPER(code)` |
| `StringHandling.CHANGE(str, old, new)` | `REPLACE(str, old, new)` |
| `TalendDate.parseDate("yyyy-MM-dd", str)` | `CAST(str AS DATE)` |
| `TalendDate.getDate()` | `CURRENT_DATE` |
| `row1.status.equals("active")` | `status = 'active'` |
| `row1.col != null` | `col IS NOT NULL` |
| `expr1 \|\| expr2` | `expr1 OR expr2` |
| `expr1 && expr2` | `expr1 AND expr2` |
| `str1 + " " + str2` | `str1 \|\| ' ' \|\| str2` |

---

## Tests

```bash
# Run all 34 tests
python3 -m pytest tests/ -v

# Run specific test class
python3 -m pytest tests/test_pipeline.py::TestComponentMapper -v

# Run with coverage
python3 -m pytest tests/ --cov=talend_to_dbt
```

Test coverage includes: XML parsing, project scanning, lineage building, layer classification, expression translation, SQL generation, platform type mapping, cost estimation, and full end-to-end pipeline.

---

## Requirements

- Python 3.11+
- Dependencies: `anthropic`, `networkx`, `pydantic`, `sqlglot`, `jinja2`, `typer`, `rich`, `pyyaml`
- Optional (API): `fastapi`, `uvicorn`, `sse-starlette`
- Optional: `ANTHROPIC_API_KEY` for Claude-powered generation

---

## License

MIT
