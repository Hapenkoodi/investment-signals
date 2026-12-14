"""The plugin port a domain implements.

A plugin does not own the model, the tracer, or the database. It contributes
tools and a list of orchestrator stages. The investing plugin is the reference.
The forest-property plugin planned for v0.5 would contribute listing tools, a
retrieval stage over brochure PDFs, a deterministic price-per-hectare stage,
and a coordinator that writes a monitoring note. It would not add a second
orchestrator.
"""

from typing import Protocol


class DomainPlugin(Protocol):
    """Metadata the CLI can list. Stage construction stays in the plugin module."""

    name: str
    description: str
    available: bool
