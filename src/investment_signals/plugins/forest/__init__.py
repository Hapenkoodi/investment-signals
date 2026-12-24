"""Finnish forest property listings.

The second domain on the same core. It brings listings, price statistics, a
valuation in code, and a monitoring note. It uses the orchestrator, the tool
registry, the guardrails, retrieval, and the run log as they are, and imports
nothing from the investing plugin.
"""


class ForestPlugin:
    name = "forest"
    description = "Finnish forest property listings, compared with past sales"
    available = True
