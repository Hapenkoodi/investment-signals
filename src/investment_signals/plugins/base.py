"""The plugin port a domain implements.

A plugin does not own the model, the tracer, or the database. It contributes
tools and a list of orchestrator stages. The investing plugin is the reference.
The forest plugin is the second domain. It contributes listing tools, retrieval
over brochures, a price-per-hectare stage in code, and a monitoring note. It has
no orchestrator of its own.
"""

from typing import Protocol


class DomainPlugin(Protocol):
    """Metadata the CLI can list. Stage construction stays in the plugin module."""

    name: str
    description: str
    available: bool
