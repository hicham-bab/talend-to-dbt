"""Pydantic models for parsed Talend job artifacts."""

from __future__ import annotations

from enum import Enum
from typing import Optional
from pydantic import BaseModel, Field


class TalendColumnDef(BaseModel):
    """A single column in a Talend schema."""
    name: str
    talend_type: str = "id_String"  # e.g. id_String, id_Integer, id_Date
    db_type: Optional[str] = None
    length: Optional[int] = None
    precision: Optional[int] = None
    nullable: bool = True
    is_key: bool = False
    default_value: Optional[str] = None
    comment: Optional[str] = None


class TalendSchema(BaseModel):
    """Schema definition from a Talend component."""
    name: str
    columns: list[TalendColumnDef] = Field(default_factory=list)


class TalendConnectionType(str, Enum):
    FLOW = "FLOW"
    MAIN = "MAIN"
    LOOKUP = "LOOKUP"
    FILTER = "FILTER"
    REJECT = "REJECT"
    ON_SUBJOB_OK = "ON_SUBJOB_OK"
    ON_SUBJOB_ERROR = "ON_SUBJOB_ERROR"
    ON_COMPONENT_OK = "ON_COMPONENT_OK"
    ON_COMPONENT_ERROR = "ON_COMPONENT_ERROR"
    RUN_IF = "RUN_IF"
    ITERATE = "ITERATE"


class TalendConnection(BaseModel):
    """A data flow or process flow link between components."""
    name: str
    source_component: str
    target_component: str
    connection_type: TalendConnectionType = TalendConnectionType.FLOW
    connection_schema: Optional[TalendSchema] = None
    filter_expression: Optional[str] = None


class TalendComponentType(str, Enum):
    TMAP = "tMap"
    TJOIN = "tJoin"
    TFILTERROW = "tFilterRow"
    TAGGREGATEROW = "tAggregateRow"
    TDBINPUT = "tDBInput"
    TDBOUTPUT = "tDBOutput"
    TMYSQLINPUT = "tMysqlInput"
    TMYSQLOUTPUT = "tMysqlOutput"
    TPOSTGRESINPUT = "tPostgresqlInput"
    TPOSTGRESOUTPUT = "tPostgresqlOutput"
    TORACLEINPUT = "tOracleInput"
    TORACLEOUTPUT = "tOracleOutput"
    TFILEINPUTDELIMITED = "tFileInputDelimited"
    TFILEOUTPUTDELIMITED = "tFileOutputDelimited"
    TUNIQROW = "tUniqRow"
    TSORTROW = "tSortRow"
    TNORMALIZE = "tNormalize"
    TDENORMALIZE = "tDenormalize"
    TRUNJOB = "tRunJob"
    TLOGROW = "tLogRow"
    TUNITE = "tUnite"
    TREPLACE = "tReplace"
    TCONVERTTYPE = "tConvertType"
    TFIXEDFLOWINPUT = "tFixedFlowInput"
    TROWGENERATOR = "tRowGenerator"
    UNKNOWN = "unknown"

    @classmethod
    def from_string(cls, value: str) -> "TalendComponentType":
        """Resolve component type from string, handling DB-specific variants."""
        for member in cls:
            if member.value == value:
                return member
        # Handle generic DB components: tMSSqlInput -> TDBINPUT
        lower = value.lower()
        if "input" in lower and ("db" in lower or "sql" in lower or "oracle" in lower
                                  or "mysql" in lower or "postgres" in lower
                                  or "snowflake" in lower or "bigquery" in lower):
            return cls.TDBINPUT
        if "output" in lower and ("db" in lower or "sql" in lower or "oracle" in lower
                                   or "mysql" in lower or "postgres" in lower
                                   or "snowflake" in lower or "bigquery" in lower):
            return cls.TDBOUTPUT
        if "fileinput" in lower:
            return cls.TFILEINPUTDELIMITED
        if "fileoutput" in lower:
            return cls.TFILEOUTPUTDELIMITED
        return cls.UNKNOWN


class TMapTableEntry(BaseModel):
    """A single mapping expression in a tMap output column."""
    column_name: str
    expression: str
    type: str = "id_String"


class TMapJoinEntry(BaseModel):
    """A join key pair in a tMap lookup."""
    input_column: str
    lookup_column: str


class TMapConfig(BaseModel):
    """Parsed tMap component configuration."""
    input_tables: list[str] = Field(default_factory=list)
    lookup_tables: list[str] = Field(default_factory=list)
    output_tables: list[str] = Field(default_factory=list)
    output_mappings: list[TMapTableEntry] = Field(default_factory=list)
    join_keys: list[TMapJoinEntry] = Field(default_factory=list)
    filter_expressions: list[str] = Field(default_factory=list)
    join_type: str = "INNER"
    reject_table: Optional[str] = None


class AggregateOperation(BaseModel):
    """A single aggregation in tAggregateRow."""
    output_column: str
    input_column: str
    function: str  # SUM, COUNT, AVG, MIN, MAX, etc.


class TalendComponent(BaseModel):
    """A single component node within a Talend job."""
    unique_name: str
    component_type: TalendComponentType
    label: Optional[str] = None
    input_schema: Optional[TalendSchema] = None
    output_schema: Optional[TalendSchema] = None

    # Component-specific config
    db_connection: Optional[str] = None
    db_schema: Optional[str] = None
    db_table: Optional[str] = None
    sql_query: Optional[str] = None
    filter_condition: Optional[str] = None
    aggregate_operations: list[AggregateOperation] = Field(default_factory=list)
    group_by_columns: list[str] = Field(default_factory=list)
    tmap_config: Optional[TMapConfig] = None
    called_job_name: Optional[str] = None
    sort_keys: list[dict] = Field(default_factory=list)
    unique_keys: list[str] = Field(default_factory=list)

    # Raw parameters for anything not specifically parsed
    raw_parameters: dict[str, str] = Field(default_factory=dict)

    @property
    def is_source(self) -> bool:
        return self.component_type in (
            TalendComponentType.TDBINPUT,
            TalendComponentType.TMYSQLINPUT,
            TalendComponentType.TPOSTGRESINPUT,
            TalendComponentType.TORACLEINPUT,
            TalendComponentType.TFILEINPUTDELIMITED,
            TalendComponentType.TFIXEDFLOWINPUT,
            TalendComponentType.TROWGENERATOR,
        )

    @property
    def is_sink(self) -> bool:
        return self.component_type in (
            TalendComponentType.TDBOUTPUT,
            TalendComponentType.TMYSQLOUTPUT,
            TalendComponentType.TPOSTGRESOUTPUT,
            TalendComponentType.TORACLEOUTPUT,
            TalendComponentType.TFILEOUTPUTDELIMITED,
            TalendComponentType.TLOGROW,
        )

    @property
    def is_passthrough(self) -> bool:
        """Components that don't add meaningful transformation."""
        return self.component_type in (
            TalendComponentType.TSORTROW,
            TalendComponentType.TLOGROW,
        )


class TalendContextVariable(BaseModel):
    """A context variable (parameter) for a job."""
    name: str
    type: str = "id_String"
    value: Optional[str] = None
    prompt: Optional[str] = None
    is_prompt: bool = False


class TalendJob(BaseModel):
    """A complete parsed Talend job."""
    name: str
    purpose: Optional[str] = None
    folder: Optional[str] = None
    components: list[TalendComponent] = Field(default_factory=list)
    connections: list[TalendConnection] = Field(default_factory=list)
    context_variables: list[TalendContextVariable] = Field(default_factory=list)
    called_jobs: list[str] = Field(default_factory=list)

    def get_component(self, unique_name: str) -> Optional[TalendComponent]:
        for c in self.components:
            if c.unique_name == unique_name:
                return c
        return None

    def source_components(self) -> list[TalendComponent]:
        targets = {c.target_component for c in self.connections
                   if c.connection_type in (TalendConnectionType.FLOW, TalendConnectionType.MAIN)}
        return [c for c in self.components if c.unique_name not in targets and c.is_source]

    def sink_components(self) -> list[TalendComponent]:
        sources = {c.source_component for c in self.connections
                   if c.connection_type in (TalendConnectionType.FLOW, TalendConnectionType.MAIN)}
        return [c for c in self.components if c.unique_name not in sources and c.is_sink]

    def data_flow_connections(self) -> list[TalendConnection]:
        return [c for c in self.connections
                if c.connection_type in (TalendConnectionType.FLOW, TalendConnectionType.MAIN,
                                         TalendConnectionType.LOOKUP, TalendConnectionType.FILTER)]


class TalendProject(BaseModel):
    """The full Talend export."""
    name: str
    jobs: list[TalendJob] = Field(default_factory=list)
    context_groups: dict[str, list[TalendContextVariable]] = Field(default_factory=dict)
    repository_schemas: dict[str, TalendSchema] = Field(default_factory=dict)
    db_connections: dict[str, dict] = Field(default_factory=dict)

    def get_job(self, name: str) -> Optional[TalendJob]:
        for j in self.jobs:
            if j.name == name:
                return j
        return None

    @property
    def total_components(self) -> int:
        return sum(len(j.components) for j in self.jobs)

    @property
    def total_connections(self) -> int:
        return sum(len(j.connections) for j in self.jobs)
