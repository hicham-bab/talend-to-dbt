"""Talend logic → dbt model SQL rewriter powered by Claude."""

from __future__ import annotations

import logging
import re

import anthropic
import sqlglot

from .prompts import build_rewriter_prompt

logger = logging.getLogger(__name__)

_REVIEW_HEADER = "-- REVIEW NEEDED: Claude could not generate valid SQL for this model\n\n"


class ClaudeRewriter:
    def __init__(self, client: anthropic.Anthropic, model: str = "claude-sonnet-4-6"):
        self.client = client
        self.model = model

    def rewrite(self, context: dict) -> str:
        """
        Generate dbt SQL for a model from Talend component context.
        Retries once if sqlglot validation fails.
        Returns SQL string (may have REVIEW NEEDED header on second failure).
        """
        system, user = build_rewriter_prompt(
            model_name=context["model_name"],
            layer=context["layer"],
            component_type=context["component_type"],
            upstream_models=context["upstream_models"],
            upstream_sources=context["upstream_sources"],
            columns=context["columns"],
            talend_logic=context["talend_logic"],
        )

        sql = self._call_claude(system, user)
        sql = self._strip_fences(sql)

        error = self._validate_sql(sql)
        if error:
            logger.warning(f"Validation failed for {context['model_name']}, retrying: {error}")
            system, user = build_rewriter_prompt(
                model_name=context["model_name"],
                layer=context["layer"],
                component_type=context["component_type"],
                upstream_models=context["upstream_models"],
                upstream_sources=context["upstream_sources"],
                columns=context["columns"],
                talend_logic=context["talend_logic"],
                error=error,
            )
            sql = self._call_claude(system, user)
            sql = self._strip_fences(sql)
            error = self._validate_sql(sql)
            if error:
                logger.error(f"Second validation failure for {context['model_name']}: {error}")
                return _REVIEW_HEADER + sql

        return sql

    def _call_claude(self, system: str, user: str) -> str:
        message = self.client.messages.create(
            model=self.model,
            max_tokens=2048,
            system=system,
            messages=[{"role": "user", "content": user}],
        )
        return message.content[0].text

    def _validate_sql(self, sql: str) -> str | None:
        """Validate that Claude's output is parseable SQL."""
        clean = sql
        clean = re.sub(r"\{\{\s*ref\(['\"](\w+)['\"]\)\s*\}\}", r"ref_\1", clean)
        clean = re.sub(
            r"\{\{\s*source\(['\"][^'\"]+['\"],\s*['\"](\w+)['\"]\)\s*\}\}",
            r"source_\1",
            clean,
        )
        try:
            result = sqlglot.parse(clean, error_level=sqlglot.ErrorLevel.RAISE)
            if not result:
                return "Empty parse result"
            return None
        except Exception as e:
            return str(e)[:200]

    def _strip_fences(self, text: str) -> str:
        text = re.sub(r"^```(?:sql|dbt)?\s*\n?", "", text, flags=re.MULTILINE)
        text = re.sub(r"\n?```\s*$", "", text, flags=re.MULTILINE)
        return text.strip()
