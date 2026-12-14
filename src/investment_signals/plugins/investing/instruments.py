"""Instrument labels shared by the portfolio, the tax file, and the importer.

``stock`` is the default so a file written before this field still loads.
"""

from __future__ import annotations


def parse_instrument(value: object, *, name: str = "") -> str:
    """Return ``stock``, ``etf``, or ``fund``.

    An empty value is a stock, unless the security name itself says ETF or
    rahasto. That name check is how a broker file without a type column can
    still be classified. It is an assumption, not a reading of a live export.
    """

    text = str(value or "").strip().casefold()
    if text in {"etf", "indeksiosuus", "indeksiosuusrahasto"} or text.startswith("etf"):
        return "etf"
    if text in {"fund", "rahasto", "sijoitusrahasto"}:
        return "fund"
    if text not in {"", "stock", "osake", "share", "equity"}:
        raise ValueError(f"instrument must be stock, etf, or fund, got {value!r}")
    haystack = name.casefold()
    if "etf" in haystack or "indeksiosuus" in haystack:
        return "etf"
    if "rahasto" in haystack or haystack.endswith(" fund") or " fund " in f" {haystack} ":
        return "fund"
    return "stock"


def grouping_sector(instrument: str, sector: str) -> str:
    """Use the instrument when the adapter has no sector.

    The brief stays in English, so the group names are ETF and Fund.
    """

    if sector and sector != "Unknown":
        return sector
    if instrument == "etf":
        return "ETF"
    if instrument == "fund":
        return "Fund"
    return sector or "Unknown"
