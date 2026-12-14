"""Schema loading node.

Loads the reflected schema for the requested datasource and attaches the semantic layer metrics/glossary to the state.
"""

from __future__ import annotations

from typing import Any

from backend.core.logging import get_logger
from backend.interfaces.database import DatabaseDialect

logger = get_logger(__name__)


class SchemaLoaderNode:
    """LangGraph node that loads the database schema."""

    def __init__(
        self,
        *,
        database: DatabaseDialect,
        metrics: list[Any] | None = None,
        glossary: dict[str, str] | None = None,
    ):
        """Initialize the schema loader.

        Args:
            database: DatabaseDialect used to reflect the schema.
            metrics: Semantic-layer metric definitions for this datasource.
            glossary: Semantic-layer glossary terms.
        """
        self._database = database
        self._metrics = metrics or []
        self._glossary = glossary or {}

    def __call__(self, state: dict[str, Any]) -> dict[str, Any]:
        """Load the schema and semantic layer.

        Args:
            state: Current graph state.

        Returns:
            State updates containing the schema and semantic layer.
        """
        schema = self._database.load_schema()
        logger.info(
            "schema_loaded",
            datasource=self._database.datasource_id,
            tables=len(schema.tables),
        )

        return {
            "schema": schema,
            "metrics": self._metrics,
            "glossary": self._glossary,
        }
