# Testing Guide — talend-to-dbt

Personal reference for testing the migration agent end-to-end.

---

## 1. Quick Smoke Test (30 seconds)

```bash
cd ~/talend-to-dbt

# Run against the included demo (3 e-commerce Talend jobs)
python3 -m talend_to_dbt.cli \
  --input ./demo/ecommerce \
  --output ./test_output \
  --platform databricks \
  --verbose

# Check the output
ls test_output/
cat test_output/dbt_project.yml
cat test_output/models/_sources.yml
cat test_output/models/staging/*.sql
cat test_output/models/intermediate/*.sql
cat test_output/models/marts/*.sql
cat test_output/COST_COMPARISON.md
```

**Expected:** 4 sources, 9 models, cost comparison report. No errors.

---

## 2. Run the Test Suite

```bash
# All 34 tests
python3 -m pytest tests/ -v

# Just the component mapper tests (expression translation)
python3 -m pytest tests/test_pipeline.py::TestComponentMapper -v

# Just the end-to-end integration test
python3 -m pytest tests/test_pipeline.py::TestFullPipeline -v
```

**Expected:** 34/34 passing in under 1 second.

---

## 3. Test Each Platform

```bash
# Databricks (Fusion-compatible: cast() only, STRING types, Unity Catalog)
python3 -m talend_to_dbt.cli --input ./demo/ecommerce --output ./test_dbx --platform databricks --no-validate
cat test_dbx/profiles.yml    # Should have type: databricks, catalog: main
cat test_dbx/dbt_project.yml # Should have require-dbt-version: [">=1.9.0"]

# Snowflake
python3 -m talend_to_dbt.cli --input ./demo/ecommerce --output ./test_sf --platform snowflake --no-validate
cat test_sf/profiles.yml     # Should have type: snowflake, warehouse, role

# BigQuery
python3 -m talend_to_dbt.cli --input ./demo/ecommerce --output ./test_bq --platform bigquery --no-validate
cat test_bq/profiles.yml     # Should have type: bigquery, method: oauth, project

# Redshift
python3 -m talend_to_dbt.cli --input ./demo/ecommerce --output ./test_rs --platform redshift --no-validate
cat test_rs/profiles.yml     # Should have type: redshift, port: 5439

# Postgres (dev/testing)
python3 -m talend_to_dbt.cli --input ./demo/ecommerce --output ./test_pg --platform postgres --no-validate
```

---

## 4. Test Claude-Powered Mode

```bash
export ANTHROPIC_API_KEY=sk-ant-...

python3 -m talend_to_dbt.cli \
  --input ./demo/ecommerce \
  --output ./test_claude \
  --platform databricks \
  --verbose

# Compare Claude output vs rule-based
diff test_output/models/staging/stg_out1.sql test_claude/models/staging/stg_out1.sql
diff test_output/models/_schema.yml test_claude/models/_schema.yml
```

**What to check:**
- Claude should produce more polished SQL with better CTE names
- Schema.yml should have richer descriptions and smarter test selection
- No `-- REVIEW NEEDED` headers (means all validations passed)

---

## 5. Test Expression Translation Quality

These are the key expressions from the demo that should translate correctly:

```bash
# Check stg_filter_active.sql — filter condition translation
cat test_output/models/staging/stg_filter_active.sql
# Expected: WHERE status = 'active' OR status = 'premium'
# NOT: WHERE status = "active") OR status = "premium")

# Check stg_out1.sql — tMap expression translation
cat test_output/models/staging/stg_out1.sql
# Expected:
#   TRIM(first_name) || ' ' || TRIM(last_name) AS full_name
#   LOWER(email) AS email
#   UPPER(country_code) AS country_code
#   status = 'premium' AS is_premium

# Check int_enriched_orders.sql — tMap join with column mapping
cat test_output/models/intermediate/int_enriched_orders.sql
# Expected: LEFT JOIN with orders.order_id = items.order_id
# NOT: duplicate CTEs or wrong alias references

# Check customer_summary.sql — aggregate
cat test_output/models/marts/customer_summary.sql
# Expected: GROUP BY customer_id, SUM(total_amount), COUNT(order_id)

# Check stg_deduplicate.sql — dedup
cat test_output/models/staging/stg_deduplicate.sql
# Expected: PARTITION BY product_id, ROW_NUMBER() = 1
```

---

## 6. Test Cost Comparator

```bash
# Check the generated report
cat test_output/COST_COMPARISON.md

# Verify the numbers make sense:
# - Talend license: $50,000 (cloud_data_integration tier)
# - Infrastructure: $24,000 ($2,000/mo × 12)
# - Maintenance: $12,000 (10% FTE × $120K salary)
# - Total Talend: $86,000/yr
#
# - dbt Cloud seats: $6,000 (5 × $100/mo × 12)
# - Model runs: small (3 jobs × 2 models × 2 runs/day × 30 days × $0.01)
# - Warehouse: depends on platform
# - Migration: 18 hours (1 simple + 2 complex jobs)
# - Payback: < 1 month

# Test via API
pip install -e ".[api]"
uvicorn talend_to_dbt.api.server:app --port 8000 &
sleep 2
curl http://localhost:8000/api/health
# Kill after testing: kill %1
```

### Test cost with different tiers:

```python
python3 -c "
from pathlib import Path
from talend_to_dbt.extraction.project_scanner import scan_talend_project
from talend_to_dbt.cost.comparator import estimate_from_project, generate_report

project = scan_talend_project(Path('./demo/ecommerce'))

# Test different scenarios
for tier in ['open_studio', 'cloud_data_integration', 'big_data', 'data_fabric']:
    c = estimate_from_project(project, talend_tier=tier)
    print(f'{tier:30s} Talend=\${c.current_annual:>10,.0f}  dbt=\${c.proposed_annual:>8,.0f}  Savings=\${c.annual_savings:>10,.0f} ({c.savings_percentage:.0f}%)')
"
```

---

## 7. Test Web UI

```bash
# Terminal 1: Backend
pip install -e ".[api]"
uvicorn talend_to_dbt.api.server:app --reload --port 8000

# Terminal 2: Frontend
cd frontend
npm install
npm run dev
```

Open `http://localhost:5173` and test:

1. **Upload** — Drag the demo ZIP or create one:
   ```bash
   cd demo && zip -r ../ecommerce_talend.zip ecommerce/ && cd ..
   ```
2. **Platform selection** — Try each platform button
3. **Analyze** — Click "Analyze Talend Project", watch SSE logs stream
4. **Lineage graph** — Nodes should appear color-coded by layer:
   - Red = source
   - Yellow = staging
   - Blue = intermediate
   - Green = mart
5. **Node click** — Click a node to see details in sidebar
6. **Generate** — Click "Generate dbt Project", watch progress
7. **Download** — Click "Download ZIP"
8. **Cost summary** — Should appear in sidebar after generation

---

## 8. Test with Real Talend Exports

To test with a customer's actual Talend project:

```bash
# Option 1: Exported ZIP from Talend Studio
# File > Export Items > Select jobs > Archive file
talend-to-dbt --input ./customer_export.zip --output ./customer_dbt --platform databricks --verbose

# Option 2: Talend project directory (from Git/SVN checkout)
talend-to-dbt --input ./TALEND_PROJECT/process/ --output ./customer_dbt --platform snowflake --verbose

# Option 3: Single .item file
talend-to-dbt --input ./path/to/single_job.item --output ./customer_dbt --platform databricks
```

**What to look for:**
- All jobs discovered (check "X jobs, Y components" in output)
- No Python tracebacks
- Generated SQL has proper `ref()` and `source()` calls
- No self-referencing models
- Cost report numbers are reasonable

### Common issues with real exports:

| Issue | Cause | Fix |
|-------|-------|-----|
| 0 jobs found | Wrong directory (need `process/` subfolder) | Point to parent directory or the folder containing `.item` files |
| Unknown component type | DB-specific component (e.g., tSnowflakeInput) | Will map to generic tDBInput/tDBOutput automatically |
| Missing tMap expressions | Complex nested tMap XML structure | Claude mode handles these better — try with API key |
| Duplicate model names | Multiple jobs writing to same table | Deduplication adds `_2`, `_3` suffixes |

---

## 9. Test Mesh Detection

The demo has 3 jobs in a flat structure (no domains), so Mesh is not recommended. To test Mesh detection, create a multi-domain structure:

```bash
# Create a multi-domain demo
mkdir -p demo/multidomain/process/marketing
mkdir -p demo/multidomain/process/finance
cp demo/ecommerce/process/load_customers.item demo/multidomain/process/marketing/MARKETING_load_customers.item
cp demo/ecommerce/process/load_orders.item demo/multidomain/process/finance/FINANCE_load_orders.item
cp demo/ecommerce/process/load_products.item demo/multidomain/process/marketing/MARKETING_load_products.item

# Run and check Mesh recommendation
python3 -m talend_to_dbt.cli --input ./demo/multidomain --output ./test_mesh --platform databricks --verbose
# Should see: "Mesh recommended" in output
```

---

## 10. Validate Generated dbt Project

If you have dbt installed:

```bash
# Using dbt-fusion
cd test_output
~/.local/bin/dbt parse --profiles-dir .

# Or standard dbt-core (needs adapter installed)
pip install dbt-postgres  # or dbt-databricks, dbt-snowflake
cd test_output
dbt parse --profiles-dir .
```

**Note:** `dbt parse` will fail if the target database isn't reachable — that's expected. It validates SQL syntax and ref/source resolution, not connectivity.

---

## Cheat Sheet

| What | Command |
|------|---------|
| Quick demo | `python3 -m talend_to_dbt.cli --input ./demo/ecommerce --output ./test --platform databricks` |
| Run tests | `python3 -m pytest tests/ -v` |
| Start API | `uvicorn talend_to_dbt.api.server:app --reload` |
| Start frontend | `cd frontend && npm run dev` |
| Check output | `find test_output -name "*.sql" \| head -20` |
| Compare platforms | Run with `--platform X` for each, diff profiles.yml |
| Claude mode | `export ANTHROPIC_API_KEY=sk-ant-... && python3 -m talend_to_dbt.cli ...` |
| Cost only | `python3 -c "from talend_to_dbt.cost.comparator import *; ..."` |
