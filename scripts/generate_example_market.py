"""Write the committed example price and FX files.

The paths are deterministic. The last close of each ticker is the round number
in END_PRICES, and the last FX rates are the round numbers in END_FX. A smooth
dip in the middle gives the risk table a drawdown to talk about.

Run from the repository root:

    uv run python scripts/generate_example_market.py
"""

import math
from datetime import date, timedelta
from pathlib import Path

START = date(2026, 9, 1)
END = date(2026, 12, 11)

END_PRICES = {
    "NOKIA.HE": 5.20,
    "FORTUM.HE": 14.50,
    "NDA-FI.HE": 11.80,
    "VOLV-B.ST": 270.0,
    "AAPL": 225.0,
    "MSFT": 415.0,
    "NORD.ETF": 50.0,
    "KESKO.HE": 21.40,
    "NESTE.HE": 18.75,
}
WOBBLE = {
    "NOKIA.HE": 0.015,
    "FORTUM.HE": 0.008,
    "NDA-FI.HE": 0.006,
    "VOLV-B.ST": 0.010,
    "AAPL": 0.012,
    "MSFT": 0.009,
    "NORD.ETF": 0.008,
    "KESKO.HE": 0.007,
    "NESTE.HE": 0.011,
}
END_FX = {"USD": 0.92, "SEK": 0.088}
START_FX = {"USD": 0.94, "SEK": 0.090}


def business_days(start: date, end: date) -> list[date]:
    days: list[date] = []
    cursor = start
    while cursor <= end:
        if cursor.weekday() < 5:
            days.append(cursor)
        cursor += timedelta(days=1)
    return days


def path_factor(index: int, count: int, wobble: float) -> float:
    progress = index / (count - 1)
    trend = 0.93 + 0.07 * progress
    dip = 0.10 * math.exp(-((progress - 0.60) ** 2) / (2 * 0.08**2))
    wave = wobble * math.sin(2 * math.pi * progress * 3)
    return trend - dip + wave


def price_rows(days: list[date]) -> list[str]:
    rows = ["date,ticker,close"]
    count = len(days)
    for ticker, end_price in END_PRICES.items():
        raw = [path_factor(index, count, WOBBLE[ticker]) for index in range(count)]
        scale = end_price / raw[-1]
        closes = [round(value * scale, 4) for value in raw]
        closes[-1] = end_price
        for day, close in zip(days, closes, strict=True):
            rows.append(f"{day.isoformat()},{ticker},{close:.4f}")
    return rows


def fx_rows(days: list[date]) -> list[str]:
    rows = ["date,currency,eur_per_unit"]
    count = len(days)
    for currency, end_rate in END_FX.items():
        start_rate = START_FX[currency]
        for index, day in enumerate(days):
            if index == count - 1:
                rate = end_rate
            else:
                progress = index / (count - 1)
                rate = round(start_rate + (end_rate - start_rate) * progress, 6)
            rows.append(f"{day.isoformat()},{currency},{rate:.6f}")
    return rows


def main() -> None:
    days = business_days(START, END)
    root = Path(__file__).resolve().parents[1] / "examples" / "market"
    root.mkdir(parents=True, exist_ok=True)
    (root / "prices.csv").write_text("\n".join(price_rows(days)) + "\n", encoding="utf-8")
    (root / "fx.csv").write_text("\n".join(fx_rows(days)) + "\n", encoding="utf-8")
    print(f"wrote {len(days)} business days to {root}")


if __name__ == "__main__":
    main()
