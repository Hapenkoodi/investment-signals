"""Plugins the CLI can name."""

from investment_signals.plugins.base import DomainPlugin
from investment_signals.plugins.forest import ForestPlugin


class InvestingPlugin:
    """Personal portfolio research. The brief pipeline is the implementation."""

    name = "investing"
    description = "Weekly research brief for a personal stock portfolio"
    available = True


def list_plugins() -> list[DomainPlugin]:
    return [InvestingPlugin(), ForestPlugin()]
