"""Parse Talend context variables and connection metadata."""

from __future__ import annotations

import logging
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Optional

from .models import TalendContextVariable

logger = logging.getLogger(__name__)


def parse_context_file(path: Path) -> dict[str, list[TalendContextVariable]]:
    """Parse a Talend context group XML file. Returns {group_name: [variables]}."""
    try:
        tree = ET.parse(path)
        root = tree.getroot()
    except ET.ParseError as e:
        logger.warning(f"Failed to parse context file {path}: {e}")
        return {}

    groups = {}
    group_name = path.stem

    variables = []
    for param in root.iter("contextParameter"):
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

    if variables:
        groups[group_name] = variables

    return groups


def extract_db_connection_from_context(
    variables: list[TalendContextVariable],
) -> Optional[dict]:
    """Try to extract database connection info from context variables."""
    var_map = {v.name: v.value for v in variables}

    # Common Talend context variable naming patterns for DB connections
    host_keys = ["host", "Host", "SERVER", "server", "DB_HOST", "db_host"]
    port_keys = ["port", "Port", "PORT", "DB_PORT", "db_port"]
    db_keys = ["database", "Database", "DB", "db", "DBNAME", "dbname", "DB_NAME", "db_name",
               "SID", "sid", "Schema", "schema"]
    user_keys = ["user", "User", "USERNAME", "username", "DB_USER", "db_user", "Login", "login"]
    pass_keys = ["password", "Password", "PASS", "pass", "DB_PASSWORD", "db_password"]

    def _find(keys: list[str]) -> Optional[str]:
        for k in keys:
            # Check both exact match and partial match
            for var_name, val in var_map.items():
                if var_name == k or var_name.endswith(f"_{k}") or var_name.endswith(f".{k}"):
                    return val
        return None

    host = _find(host_keys)
    if not host:
        return None

    return {
        "host": host,
        "port": _find(port_keys) or "5432",
        "database": _find(db_keys) or "",
        "user": _find(user_keys) or "",
        "password": _find(pass_keys) or "",
    }
