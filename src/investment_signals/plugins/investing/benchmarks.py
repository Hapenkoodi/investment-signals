"""The indexes the portfolio can be compared with.

Each one is a Yahoo symbol. An index that includes dividends is preferred,
because the portfolio's own return includes them. An index without them is
marked, since it makes the portfolio look better than it was.
"""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class Benchmark:
    code: str
    name: str
    symbol: str
    currency: str
    note: str


NONE = "none"
DEFAULT = "msci_world"
BENCHMARKS: tuple[Benchmark, ...] = (
    Benchmark(
        "msci_world",
        "MSCI World",
        "EUNL.DE",
        "EUR",
        "MSCI World is followed through an ETF that reinvests its dividends, "
        "so the fund's costs are in the figure.",
    ),
    Benchmark(
        "sp500",
        "S&P 500",
        "^SP500TR",
        "USD",
        "The S&P 500 series includes dividends and is converted to euros.",
    ),
    Benchmark(
        "omx_helsinki",
        "OMX Helsinki Cap",
        "^OMXHCAPGI",
        "EUR",
        "The OMX Helsinki Cap series includes dividends.",
    ),
    Benchmark(
        "omxh25",
        "OMXH25",
        "^OMXH25",
        "EUR",
        "The OMXH25 series does not include dividends, so the comparison favors the portfolio. "
        "OMX Helsinki Cap in Settings includes them.",
    ),
)
# The example prices hold one made-up index, whichever is chosen.
EXAMPLE = Benchmark("example", "Example index", "DEMO.INDEX", "EUR", "The index is made up.")


def benchmark(code: str) -> Benchmark | None:
    """The index with this code, or None for "none"."""

    return next((item for item in BENCHMARKS if item.code == code), None)
