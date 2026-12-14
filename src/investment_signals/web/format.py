"""Finnish display of amounts the code has already computed."""


def fi_number(value: float, digits: int = 2) -> str:
    sign = "-" if value < 0 else ""
    text = f"{abs(value):,.{digits}f}"
    whole, frac = text.split(".")
    return f"{sign}{whole.replace(',', ' ')},{frac}"


def fi_eur(value: float) -> str:
    return f"{fi_number(value)} €"


def fi_pct(value: float) -> str:
    return f"{fi_number(value * 100, 1)} %"


def account_fi(account: str) -> str:
    if account.strip().casefold().replace("ä", "a") in {"osakesaastotili", "osas"}:
        return "Osakesäästötili"
    return "Arvo-osuustili"


def action_fi(action: str) -> str:
    return {"buy": "Osto", "sell": "Myynti", "dividend": "Osinko"}.get(action, action)
