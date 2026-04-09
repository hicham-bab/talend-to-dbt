"""Tests for the talend-to-dbt migration pipeline."""

from __future__ import annotations

import pytest
from pathlib import Path

DEMO_DIR = Path(__file__).parent.parent / "demo" / "ecommerce"


# ── Extraction Tests ──

class TestXMLParser:
    def test_parse_load_customers(self):
        from talend_to_dbt.extraction.xml_parser import parse_item_file

        job = parse_item_file(DEMO_DIR / "process" / "load_customers.item")
        assert job is not None
        assert job.name == "load_customers"
        assert len(job.components) == 4  # Input, Filter, Map, Output
        assert len(job.connections) == 3

    def test_parse_components(self):
        from talend_to_dbt.extraction.xml_parser import parse_item_file

        job = parse_item_file(DEMO_DIR / "process" / "load_customers.item")
        comp_types = [c.component_type.value for c in job.components]
        assert "tPostgresqlInput" in comp_types
        assert "tFilterRow" in comp_types
        assert "tMap" in comp_types
        assert "tPostgresqlOutput" in comp_types

    def test_parse_schema(self):
        from talend_to_dbt.extraction.xml_parser import parse_item_file

        job = parse_item_file(DEMO_DIR / "process" / "load_customers.item")
        input_comp = next(c for c in job.components if "Input" in c.component_type.value)
        assert input_comp.output_schema is not None
        col_names = [c.name for c in input_comp.output_schema.columns]
        assert "customer_id" in col_names
        assert "email" in col_names

    def test_parse_tmap_config(self):
        from talend_to_dbt.extraction.xml_parser import parse_item_file

        job = parse_item_file(DEMO_DIR / "process" / "load_customers.item")
        tmap = next(c for c in job.components if c.component_type.value == "tMap")
        assert tmap.tmap_config is not None
        assert len(tmap.tmap_config.output_mappings) > 0
        mapping_names = [m.column_name for m in tmap.tmap_config.output_mappings]
        assert "full_name" in mapping_names
        assert "email" in mapping_names

    def test_parse_context_variables(self):
        from talend_to_dbt.extraction.xml_parser import parse_item_file

        job = parse_item_file(DEMO_DIR / "process" / "load_customers.item")
        assert len(job.context_variables) > 0
        var_names = [v.name for v in job.context_variables]
        assert "db_host" in var_names

    def test_parse_filter_condition(self):
        from talend_to_dbt.extraction.xml_parser import parse_item_file

        job = parse_item_file(DEMO_DIR / "process" / "load_customers.item")
        filter_comp = next(c for c in job.components if c.component_type.value == "tFilterRow")
        assert filter_comp.filter_condition is not None
        assert "status" in filter_comp.filter_condition

    def test_parse_load_orders_lookup(self):
        from talend_to_dbt.extraction.xml_parser import parse_item_file

        job = parse_item_file(DEMO_DIR / "process" / "load_orders.item")
        assert job is not None
        tmap = next(c for c in job.components if c.component_type.value == "tMap")
        assert tmap.tmap_config is not None
        assert len(tmap.tmap_config.lookup_tables) > 0  # items is a lookup

    def test_parse_aggregate(self):
        from talend_to_dbt.extraction.xml_parser import parse_item_file

        job = parse_item_file(DEMO_DIR / "process" / "load_orders.item")
        agg = next(c for c in job.components if c.component_type.value == "tAggregateRow")
        assert len(agg.aggregate_operations) >= 2
        funcs = [op.function for op in agg.aggregate_operations]
        assert "SUM" in funcs
        assert "COUNT" in funcs


class TestProjectScanner:
    def test_scan_project(self):
        from talend_to_dbt.extraction.project_scanner import scan_talend_project

        project = scan_talend_project(DEMO_DIR)
        assert project.name == "ecommerce"
        assert len(project.jobs) == 3
        assert project.total_components > 0
        assert project.total_connections > 0

    def test_job_names(self):
        from talend_to_dbt.extraction.project_scanner import scan_talend_project

        project = scan_talend_project(DEMO_DIR)
        names = sorted(j.name for j in project.jobs)
        assert names == ["load_customers", "load_orders", "load_products"]


# ── Graph Tests ──

class TestLineageBuilder:
    @pytest.fixture
    def project(self):
        from talend_to_dbt.extraction.project_scanner import scan_talend_project
        return scan_talend_project(DEMO_DIR)

    def test_build_graph(self, project):
        from talend_to_dbt.graph.lineage_builder import LineageBuilder

        builder = LineageBuilder(project)
        graph = builder.build()
        assert graph.number_of_nodes() > 0
        assert graph.number_of_edges() > 0

    def test_no_passthrough_nodes(self, project):
        from talend_to_dbt.graph.lineage_builder import LineageBuilder

        builder = LineageBuilder(project)
        graph = builder.build()
        for _, attrs in graph.nodes(data=True):
            assert not attrs.get("is_passthrough", False)

    def test_source_nodes_have_tables(self, project):
        from talend_to_dbt.graph.lineage_builder import LineageBuilder

        builder = LineageBuilder(project)
        graph = builder.build()
        for _, attrs in graph.nodes(data=True):
            if attrs.get("is_source"):
                assert attrs.get("db_table"), f"Source node missing db_table"


class TestClassifier:
    @pytest.fixture
    def dag(self):
        from talend_to_dbt.extraction.project_scanner import scan_talend_project
        from talend_to_dbt.graph.lineage_builder import LineageBuilder
        from talend_to_dbt.graph.classifier import LayerClassifier

        project = scan_talend_project(DEMO_DIR)
        builder = LineageBuilder(project)
        graph = builder.build()
        classifier = LayerClassifier(graph, project)
        return classifier.classify()

    def test_has_all_layers(self, dag):
        layers = set(n.layer for n in dag.nodes)
        assert "source" in layers
        assert "staging" in layers or "intermediate" in layers
        assert "mart" in layers

    def test_unique_model_names(self, dag):
        names = [n.dbt_model_name for n in dag.nodes]
        assert len(names) == len(set(names)), f"Duplicate names: {[n for n in names if names.count(n) > 1]}"

    def test_sources_are_source_layer(self, dag):
        for n in dag.nodes:
            if n.component_type in ("tPostgresqlInput", "tDBInput"):
                assert n.layer == "source"

    def test_sinks_are_mart_layer(self, dag):
        for n in dag.nodes:
            if n.component_type in ("tPostgresqlOutput", "tDBOutput"):
                assert n.layer == "mart"

    def test_topological_order(self, dag):
        ordered = dag.topological_order()
        assert len(ordered) > 0
        # No sources in topological order
        for n in ordered:
            assert n.layer != "source"


# ── Generation Tests ──

class TestComponentMapper:
    def test_translate_filter_condition(self):
        from talend_to_dbt.generation.component_mapper import _translate_talend_condition

        result = _translate_talend_condition('row1.status.equals("active") || row1.status.equals("premium")')
        assert "= 'active'" in result
        assert "OR" in result
        assert "= 'premium'" in result
        assert ")" not in result or result.count("(") >= result.count(")")

    def test_translate_tmap_expression_trim(self):
        from talend_to_dbt.generation.component_mapper import _translate_tmap_expression

        result = _translate_tmap_expression("StringHandling.TRIM(row1.first_name)", {})
        assert "TRIM(" in result

    def test_translate_tmap_expression_lower(self):
        from talend_to_dbt.generation.component_mapper import _translate_tmap_expression

        result = _translate_tmap_expression("StringHandling.DOWNCASE(row1.email)", {})
        assert "LOWER(" in result

    def test_translate_tmap_expression_upper(self):
        from talend_to_dbt.generation.component_mapper import _translate_tmap_expression

        result = _translate_tmap_expression("StringHandling.UPCASE(row1.code)", {})
        assert "UPPER(" in result

    def test_map_aggregate_row(self):
        from talend_to_dbt.generation.component_mapper import map_aggregate_row

        result = map_aggregate_row(
            "{{ ref('orders') }}",
            ["customer_id"],
            [{"function": "SUM", "input_column": "amount", "output_column": "total"}],
            [],
        )
        assert "GROUP BY customer_id" in result
        assert "SUM(amount) AS total" in result

    def test_map_uniq_row(self):
        from talend_to_dbt.generation.component_mapper import map_uniq_row

        result = map_uniq_row(
            "{{ ref('products') }}",
            ["product_id"],
            [{"name": "product_id"}, {"name": "name"}],
        )
        assert "PARTITION BY product_id" in result
        assert "ROW_NUMBER()" in result
        assert "_row_num = 1" in result

    def test_map_tmap_single_source(self):
        from talend_to_dbt.generation.component_mapper import map_tmap

        result = map_tmap(
            upstream_refs={"row1": "{{ ref('stg_customers') }}"},
            output_mappings=[
                {"column_name": "id", "expression": "row1.customer_id", "type": "id_Integer"},
                {"column_name": "email", "expression": "StringHandling.DOWNCASE(row1.email)", "type": "id_String"},
            ],
            join_keys=[],
            join_type="INNER",
            filter_expressions=[],
            columns=[],
        )
        assert "LOWER(" in result
        assert "AS email" in result
        assert "ref('stg_customers')" in result

    def test_map_tmap_with_join(self):
        from talend_to_dbt.generation.component_mapper import map_tmap

        result = map_tmap(
            upstream_refs={
                "orders": "{{ source('public', 'raw_orders') }}",
                "items": "{{ source('public', 'raw_items') }}",
            },
            output_mappings=[
                {"column_name": "order_id", "expression": "orders.order_id", "type": "id_Integer"},
                {"column_name": "quantity", "expression": "items.quantity", "type": "id_Integer"},
            ],
            join_keys=[{"input_column": "orders.order_id", "lookup_column": "order_id"}],
            join_type="LEFT_OUTER",
            filter_expressions=[],
            columns=[],
        )
        assert "LEFT JOIN" in result
        assert "orders" in result
        assert "items" in result


class TestRuleBasedRewriter:
    @pytest.fixture
    def dag(self):
        from talend_to_dbt.extraction.project_scanner import scan_talend_project
        from talend_to_dbt.graph.lineage_builder import LineageBuilder
        from talend_to_dbt.graph.classifier import LayerClassifier

        project = scan_talend_project(DEMO_DIR)
        builder = LineageBuilder(project)
        graph = builder.build()
        classifier = LayerClassifier(graph, project)
        return classifier.classify()

    def test_generates_sql_for_all_models(self, dag):
        from talend_to_dbt.generation.context_builder import ContextBuilder
        from talend_to_dbt.generation.rule_based_rewriter import rewrite_to_dbt

        ctx_builder = ContextBuilder(dag)
        for node in dag.non_sources():
            ctx = ctx_builder.build_context(node)
            sql = rewrite_to_dbt(ctx)
            assert sql, f"Empty SQL for {node.dbt_model_name}"
            assert "SELECT" in sql, f"No SELECT in SQL for {node.dbt_model_name}"
            assert "FROM" in sql, f"No FROM in SQL for {node.dbt_model_name}"


# ── Platform Tests ──

class TestPlatformAdapters:
    def test_databricks_type_mapping(self):
        from talend_to_dbt.platform.databricks import DatabricksAdapter
        from talend_to_dbt.platform.models import PlatformConfig, DataPlatform

        adapter = DatabricksAdapter(PlatformConfig(platform=DataPlatform.DATABRICKS))
        assert adapter.map_data_type("id_String") == "STRING"
        assert adapter.map_data_type("id_Integer") == "INT"
        assert adapter.map_data_type("id_Boolean") == "BOOLEAN"
        assert adapter.map_data_type("id_Date") == "DATE"

    def test_snowflake_type_mapping(self):
        from talend_to_dbt.platform.snowflake import SnowflakeAdapter
        from talend_to_dbt.platform.models import PlatformConfig, DataPlatform

        adapter = SnowflakeAdapter(PlatformConfig(platform=DataPlatform.SNOWFLAKE))
        assert adapter.map_data_type("id_String") == "VARCHAR"
        assert adapter.map_data_type("id_Integer") == "INTEGER"

    def test_adapter_factory(self):
        from talend_to_dbt.platform.adapter import get_adapter
        from talend_to_dbt.platform.models import PlatformConfig, DataPlatform

        for platform in DataPlatform:
            adapter = get_adapter(PlatformConfig(platform=platform))
            assert adapter.profiles_yml()
            assert adapter.adapter_name()

    def test_databricks_sql_adaptation(self):
        from talend_to_dbt.platform.databricks import DatabricksAdapter
        from talend_to_dbt.platform.models import PlatformConfig, DataPlatform

        adapter = DatabricksAdapter(PlatformConfig(platform=DataPlatform.DATABRICKS))
        sql = adapter.adapt_sql("SELECT x::int FROM t")
        assert "cast(x as int)" in sql


# ── Cost Tests ──

class TestCostComparator:
    def test_estimate_from_project(self):
        from talend_to_dbt.extraction.project_scanner import scan_talend_project
        from talend_to_dbt.cost.comparator import estimate_from_project

        project = scan_talend_project(DEMO_DIR)
        comparison = estimate_from_project(project)
        assert comparison.current_annual > 0
        assert comparison.proposed_annual > 0
        assert comparison.migration.total_jobs == 3

    def test_cost_report_generation(self):
        from talend_to_dbt.extraction.project_scanner import scan_talend_project
        from talend_to_dbt.cost.comparator import estimate_from_project, generate_report

        project = scan_talend_project(DEMO_DIR)
        comparison = estimate_from_project(project)
        report = generate_report(comparison)
        assert "Talend" in report
        assert "dbt Cloud" in report
        assert "Savings" in report


# ── Integration Test ──

class TestFullPipeline:
    def test_end_to_end_rule_based(self, tmp_path):
        """Full pipeline: parse -> graph -> classify -> generate -> verify files exist."""
        import asyncio
        from talend_to_dbt.extraction.project_scanner import scan_talend_project
        from talend_to_dbt.graph.lineage_builder import LineageBuilder
        from talend_to_dbt.graph.classifier import LayerClassifier
        from talend_to_dbt.output.scaffolder import ProjectScaffolder
        from talend_to_dbt.platform.adapter import get_adapter
        from talend_to_dbt.platform.models import PlatformConfig, DataPlatform

        project = scan_talend_project(DEMO_DIR)
        builder = LineageBuilder(project)
        graph = builder.build()
        classifier = LayerClassifier(graph, project)
        dag = classifier.classify()
        adapter = get_adapter(PlatformConfig(platform=DataPlatform.DATABRICKS))

        scaffolder = ProjectScaffolder(
            dag=dag,
            project=project,
            output_dir=tmp_path / "output",
            adapter=adapter,
        )
        asyncio.run(scaffolder.scaffold())

        output = tmp_path / "output"
        assert (output / "dbt_project.yml").exists()
        assert (output / "profiles.yml").exists()
        assert (output / "models" / "_sources.yml").exists()
        assert (output / "models" / "_schema.yml").exists()

        # Should have SQL files in models directories
        sql_files = list(output.rglob("*.sql"))
        assert len(sql_files) >= 5, f"Only {len(sql_files)} SQL files generated"

        # Verify no self-referencing models
        for sql_file in sql_files:
            content = sql_file.read_text()
            model_name = sql_file.stem
            assert f"ref('{model_name}')" not in content, f"{model_name} references itself"
