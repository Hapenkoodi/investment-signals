"""Errors raised by the tax library when the input cannot be calculated."""


class TaxError(Exception):
    """Base class for tax-library errors."""


class TaxInputError(TaxError):
    """The transactions are incomplete or inconsistent."""
