"""Generate schema.yml entries via Claude."""

from __future__ import annotations

import logging
import re

import anthropic
import yaml

from .prompts import build_schema_writer_prompt

logger = logging.getLogger(__name__)

_FALLBACK_YAML_TEMPLATE = """\
  - name: {model_name}
    description: "Auto-generated model — review needed"
    columns: []
"""


class ClaudeSchemaWriter:
    def __init__(self, client: anthropic.Anthropic, model: str = "claude-sonnet-4-6"):
        self.client = client
        self.model = model

    def generate(self, context: dict, dbt_sql: str) -> str:
        """Generate a schema.yml entry for a model."""
        system, user = build_schema_writer_prompt(
            model_name=context["model_name"],
            layer=context["layer"],
            component_type=context["component_type"],
            columns=context["columns"],
            dbt_sql=dbt_sql,
            upstream_models=context["upstream_models"],
        )

        raw = self._call_claude(system, user)
        raw = self._strip_fences(raw)

        if not self._is_valid_yaml(raw):
            logger.warning(f"Invalid YAML for {context['model_name']}, using fallback")
            return _FALLBACK_YAML_TEMPLATE.format(model_name=context["model_name"])

        return raw

    def _call_claude(self, system: str, user: str) -> str:
        message = self.client.messages.create(
            model=self.model,
            max_tokens=1024,
            system=system,
            messages=[{"role": "user", "content": user}],
        )
        return message.content[0].text

    def _is_valid_yaml(self, text: str) -> bool:
        try:
            yaml.safe_load(text)
            return True
        except yaml.YAMLError:
            return False

    def _strip_fences(self, text: str) -> str:
        text = re.sub(r"^```(?:yaml|yml)?\s*\n?", "", text, flags=re.MULTILINE)
        text = re.sub(r"\n?```\s*$", "", text, flags=re.MULTILINE)
        return text.strip()
