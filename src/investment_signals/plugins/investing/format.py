"""Display helpers shared by the risk rules and the brief.

Rounding lives here so a table cell and an alert message cannot drift apart.
"""


def eur(value: float) -> str:
    """Format an amount as euros with a thousands separator."""

    return f"{value:,.2f} EUR"


def pct(value: float) -> str:
    """Format a fraction as a percent with one decimal place."""

    return f"{value * 100:.1f}%"


def money_number(value: float) -> float:
    """Round an amount to cents for the machine-readable facts block."""

    return round(value + 1e-9, 2)


def ratio_number(value: float) -> float:
    """Round a ratio for the machine-readable facts block."""

    return round(value, 6)
