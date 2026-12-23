"""English display of amounts the code has already computed."""


def money(value: float, *, signed: bool = False, code: str = "EUR") -> str:
    sign = ""
    if value < 0:
        sign = "−"
    elif signed and value > 0:
        sign = "+"
    return f"{sign}{abs(value):,.2f} {code}"


def percent(value: float, *, signed: bool = False) -> str:
    sign = ""
    if value < 0:
        sign = "−"
    elif signed and value > 0:
        sign = "+"
    return f"{sign}{abs(value) * 100:,.1f}%"


def account_label(account: str) -> str:
    if account.strip().casefold().replace("ä", "a") in {"osakesaastotili", "osas"}:
        return "Equity savings account"
    return "Book-entry account"


def action_label(action: str) -> str:
    return {
        "buy": "Buy",
        "sell": "Sell",
        "dividend": "Dividend",
        "osa_withdrawal": "Equity savings withdrawal",
        "osa_closure": "Equity savings closure",
    }.get(action, action)


def instrument_label(value: str) -> str:
    return {"stock": "Stock", "etf": "ETF", "fund": "Fund"}.get(value, value)


def share_count(value: float) -> str:
    """``2000.0`` becomes ``2,000`` and ``12.5000`` becomes ``12.5``."""

    if value == int(value):
        return f"{int(value):,}"
    return f"{value:,.4f}".rstrip("0").rstrip(".")
