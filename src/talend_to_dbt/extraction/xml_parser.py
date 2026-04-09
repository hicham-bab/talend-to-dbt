"""Parse Talend .item XML files into Pydantic models."""

from __future__ import annotations

import logging
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Optional

from .models import (
    AggregateOperation,
    TalendComponent,
    TalendComponentType,
    TalendColumnDef,
    TalendConnection,
    TalendConnectionType,
    TalendContextVariable,
    TalendJob,
    TalendSchema,
    TMapConfig,
    TMapJoinEntry,
    TMapTableEntry,
)

logger = logging.getLogger(__name__)

# Talend XML namespaces
_NS = {
    "talendfile": "platform:/resource/org.talend.model/model/TalendFile.xsd",
    "xmi": "http://www.omg.org/XMI",
    "xsi": "http://www.w3.org/2001/XMLSchema-instance",
}


def parse_item_file(path: Path) -> Optional[TalendJob]:
    """Parse a single .item XML file into a TalendJob."""
    try:
        tree = ET.parse(path)
        root = tree.getroot()
    except ET.ParseError as e:
        logger.warning(f"Failed to parse XML {path}: {e}")
        return None

    job_name = path.stem
    # Try to get job name from XML attributes
    for attr in ("name", "label"):
        if root.get(attr):
            job_name = root.get(attr)
            break

    components = _parse_components(root)
    connections = _parse_connections(root)
    context_vars = _parse_context_variables(root)

    # Detect tRunJob references
    called_jobs = []
    for comp in components:
        if comp.component_type == TalendComponentType.TRUNJOB and comp.called_job_name:
            called_jobs.append(comp.called_job_name)

    folder = None
    if "/" in str(path):
        # Try to infer folder from path structure
        parts = path.parts
        for i, part in enumerate(parts):
            if part in ("process", "jobs", "Job Designs"):
                folder = "/".join(parts[i + 1:-1]) if i + 1 < len(parts) - 1 else None
                break

    return TalendJob(
        name=job_name,
        purpose=_get_element_param(root, "PURPOSE"),
        folder=folder,
        components=components,
        connections=connections,
        context_variables=context_vars,
        called_jobs=called_jobs,
    )


def _parse_components(root: ET.Element) -> list[TalendComponent]:
    """Extract all component nodes from the XML."""
    components = []

    for node in root.iter("node"):
        comp_name = node.get("componentName", "")
        unique_name = node.get("uniqueName", "")
        if not comp_name or not unique_name:
            continue

        comp_type = TalendComponentType.from_string(comp_name)

        component = TalendComponent(
            unique_name=unique_name,
            component_type=comp_type,
            label=_get_element_param(node, "LABEL") or unique_name,
        )

        # Parse parameters
        params = _get_all_params(node)
        component.raw_parameters = params

        # Extract common fields
        component.db_connection = params.get("CONNECTION") or params.get("DBNAME")
        component.db_schema = params.get("SCHEMA_DB") or params.get("SCHEMA")
        component.db_table = params.get("TABLE") or params.get("TABLENAME")
        component.sql_query = params.get("QUERY") or params.get("QUERYSTORE")
        component.filter_condition = params.get("CONDITION") or params.get("CONDITIONS")
        component.called_job_name = params.get("PROCESS") or params.get("PROCESS:PROCESS_TYPE_PROCESS")

        # Parse schemas (metadata)
        schemas = _parse_node_schemas(node)
        if schemas:
            component.output_schema = schemas[0]  # First schema is typically output
            if len(schemas) > 1:
                component.input_schema = schemas[1]

        # Parse tMap config
        if comp_type == TalendComponentType.TMAP:
            component.tmap_config = _parse_tmap_config(node, params)

        # Parse tAggregateRow config
        if comp_type == TalendComponentType.TAGGREGATEROW:
            component.aggregate_operations = _parse_aggregate_config(node, params)
            component.group_by_columns = _parse_list_param(params.get("GROUP_BY", ""))

        # Parse tUniqRow config
        if comp_type == TalendComponentType.TUNIQROW:
            component.unique_keys = _parse_list_param(params.get("KEY_ATTRIBUTE", ""))

        # Parse tSortRow config
        if comp_type == TalendComponentType.TSORTROW:
            component.sort_keys = _parse_sort_config(params)

        components.append(component)

    return components


def _parse_connections(root: ET.Element) -> list[TalendConnection]:
    """Extract all connections from the XML."""
    connections = []

    for conn in root.iter("connection"):
        conn_type_str = conn.get("connectorName", "FLOW")
        source = conn.get("source", "")
        target = conn.get("target", "")
        name = conn.get("label", "") or conn.get("uniqueName", f"{source}_to_{target}")

        if not source or not target:
            continue

        # Map connector name to our enum
        type_map = {
            "FLOW": TalendConnectionType.FLOW,
            "MAIN": TalendConnectionType.MAIN,
            "LOOKUP": TalendConnectionType.LOOKUP,
            "FILTER": TalendConnectionType.FILTER,
            "REJECT": TalendConnectionType.REJECT,
            "ON_SUBJOB_OK": TalendConnectionType.ON_SUBJOB_OK,
            "ON_SUBJOB_ERROR": TalendConnectionType.ON_SUBJOB_ERROR,
            "ON_COMPONENT_OK": TalendConnectionType.ON_COMPONENT_OK,
            "ON_COMPONENT_ERROR": TalendConnectionType.ON_COMPONENT_ERROR,
            "RUN_IF": TalendConnectionType.RUN_IF,
            "ITERATE": TalendConnectionType.ITERATE,
        }
        conn_type = type_map.get(conn_type_str, TalendConnectionType.FLOW)

        connections.append(TalendConnection(
            name=name,
            source_component=source,
            target_component=target,
            connection_type=conn_type,
        ))

    return connections


def _parse_context_variables(root: ET.Element) -> list[TalendContextVariable]:
    """Extract context variables from the XML."""
    variables = []

    for ctx in root.iter("context"):
        for param in ctx.iter("contextParameter"):
            name = param.get("name", "")
            if not name:
                continue
            variables.append(TalendContextVariable(
                name=name,
                type=param.get("type", "id_String"),
                value=param.get("value"),
                prompt=param.get("prompt"),
                is_prompt=param.get("promptNeeded", "false").lower() == "true",
            ))

    return variables


def _parse_node_schemas(node: ET.Element) -> list[TalendSchema]:
    """Parse metadata/schema definitions within a component node."""
    schemas = []

    for metadata in node.iter("metadata"):
        schema_name = metadata.get("name", "")
        if metadata.get("connector") == "REJECT":
            continue

        columns = []
        for col in metadata.iter("column"):
            col_name = col.get("name", "")
            if not col_name:
                continue
            columns.append(TalendColumnDef(
                name=col_name,
                talend_type=col.get("type", col.get("talendType", "id_String")),
                db_type=col.get("dbType"),
                length=_safe_int(col.get("length")),
                precision=_safe_int(col.get("precision")),
                nullable=col.get("nullable", "true").lower() == "true",
                is_key=col.get("key", "false").lower() == "true",
                default_value=col.get("default"),
                comment=col.get("comment"),
            ))

        if columns:
            schemas.append(TalendSchema(name=schema_name, columns=columns))

    return schemas


def _parse_tmap_config(node: ET.Element, params: dict) -> TMapConfig:
    """Parse tMap-specific configuration."""
    config = TMapConfig()

    # tMap has complex internal XML structure
    # Input tables come from incoming connections
    # Output tables and mappings come from elementParameter with FIELD="MAP"
    # The actual mapping expressions are in nested structures

    # Parse from elementParameter entries
    for ep in node.iter("elementParameter"):
        field = ep.get("field", "")
        name = ep.get("name", "")

        if name == "MAP":
            # The tMap mapping definition (may be serialized differently)
            pass

    # Parse output mappings from nodeData if present
    for node_data in node.iter("nodeData"):
        # Input tables
        for input_table in node_data.iter("inputTables"):
            table_name = input_table.get("name", "")
            lookup = input_table.get("lookupMode")
            if table_name:
                if lookup:
                    config.lookup_tables.append(table_name)
                else:
                    config.input_tables.append(table_name)

            # Parse join keys from matchingMode entries
            for match_entry in input_table.iter("mapperTableEntries"):
                expr = match_entry.get("expression", "")
                col_name = match_entry.get("name", "")
                if expr and col_name and lookup:
                    config.join_keys.append(TMapJoinEntry(
                        input_column=expr,
                        lookup_column=col_name,
                    ))

        # Output tables
        for output_table in node_data.iter("outputTables"):
            table_name = output_table.get("name", "")
            is_reject = output_table.get("reject", "false").lower() == "true"

            if is_reject:
                config.reject_table = table_name
            elif table_name:
                config.output_tables.append(table_name)

            # Parse output column mappings
            for entry in output_table.iter("mapperTableEntries"):
                col_name = entry.get("name", "")
                expression = entry.get("expression", "")
                col_type = entry.get("type", "id_String")
                if col_name and expression:
                    config.output_mappings.append(TMapTableEntry(
                        column_name=col_name,
                        expression=expression,
                        type=col_type,
                    ))

        # Filter expressions on output tables
        for output_table in node_data.iter("outputTables"):
            expr_filter = output_table.get("expressionFilter")
            if expr_filter:
                config.filter_expressions.append(expr_filter)

    # Detect join type from params
    join_type = params.get("JOIN_MODEL", params.get("JOIN_TYPE", "INNER"))
    config.join_type = join_type

    return config


def _parse_aggregate_config(node: ET.Element, params: dict) -> list[AggregateOperation]:
    """Parse tAggregateRow configuration."""
    operations = []

    # Look for OPERATIONS parameter which contains aggregation definitions
    for ep in node.iter("elementParameter"):
        name = ep.get("name", "")
        if name == "OPERATIONS":
            for item in ep.iter("elementValue"):
                elem_ref = item.get("elementRef", "")
                value = item.get("value", "")
                # Aggregate operations are typically defined in groups
                # with INPUT_COLUMN, FUNCTION, OUTPUT_COLUMN
                if elem_ref and value:
                    # Simplified: collect key-value pairs
                    pass

    # Alternative: parse from raw params
    # Talend stores operations as indexed params like OPERATIONS.INPUT_COLUMN[0], etc.
    op_inputs = []
    op_functions = []
    op_outputs = []
    for key, val in params.items():
        if "INPUT_COLUMN" in key:
            op_inputs.append(val.strip('"'))
        elif "FUNCTION" in key and "GROUP" not in key:
            op_functions.append(val.strip('"'))
        elif "OUTPUT_COLUMN" in key:
            op_outputs.append(val.strip('"'))

    for i in range(min(len(op_inputs), len(op_functions), len(op_outputs))):
        operations.append(AggregateOperation(
            input_column=op_inputs[i],
            function=op_functions[i],
            output_column=op_outputs[i],
        ))

    return operations


def _parse_sort_config(params: dict) -> list[dict]:
    """Parse tSortRow configuration."""
    keys = []
    sort_cols = []
    sort_orders = []
    for key, val in params.items():
        if "SCHEMA_COLUMN" in key:
            sort_cols.append(val.strip('"'))
        elif "ORDER" in key:
            sort_orders.append(val.strip('"'))

    for i in range(min(len(sort_cols), len(sort_orders))):
        keys.append({"column": sort_cols[i], "order": sort_orders[i]})
    return keys


def _get_element_param(node: ET.Element, name: str) -> Optional[str]:
    """Get a single elementParameter value by name."""
    for ep in node.iter("elementParameter"):
        if ep.get("name") == name:
            return ep.get("value")
    return None


def _get_all_params(node: ET.Element) -> dict[str, str]:
    """Get all elementParameter name->value pairs from a node."""
    params = {}
    for ep in node.iter("elementParameter"):
        name = ep.get("name", "")
        value = ep.get("value", "")
        if name:
            params[name] = value
    return params


def _parse_list_param(value: str) -> list[str]:
    """Parse a comma/semicolon separated parameter into a list."""
    if not value:
        return []
    return [v.strip().strip('"').strip("'") for v in value.replace(";", ",").split(",") if v.strip()]


def _safe_int(value: Optional[str]) -> Optional[int]:
    """Safely convert string to int."""
    if value is None:
        return None
    try:
        return int(value)
    except (ValueError, TypeError):
        return None
