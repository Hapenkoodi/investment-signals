"""Finnish forest property listings, planned for v0.5.

The core is ready for this plugin in the following shape:

- tools: fetch a listing, parse a brochure PDF, compute euros per hectare
- memory: index brochure text in the same vector store
- a deterministic stage for area, price, and distance figures
- a coordinator stage that writes a short monitoring brief

The model would interpret the listings. It would not compute the prices.
"""

from typing import NoReturn


class ForestPlugin:
    """Placeholder registered so the extension point is visible."""

    name = "forest"
    description = "Finnish forest property listings (planned for v0.5)"
    available = False

    def build_stages(self) -> NoReturn:
        raise NotImplementedError(
            "The forest property plugin is planned for v0.5. "
            "See the module docstring for the stages it will add."
        )
