"""Write the committed example price and FX files.

The companies are fictional, so the paths can tell a story without saying
anything about a real listing. Two years of business days, built from a seeded
random walk: one market factor that every name follows by its beta, a sell-off
in March and April 2026 and the recovery after it, and each name's own noise.
Each path is then tilted so that it gains or loses its STORY return over the
two years, and scaled so that the last close is the round number in
END_PRICES. The same seed gives the same files on every run.

Run from the repository root:

    uv run python scripts/generate_example_market.py
"""

import math
import random
from datetime import date, timedelta
from pathlib import Path

SEED = 2026
START = date(2024, 12, 2)
END = date(2026, 12, 11)

END_PRICES = {
    "PTEL.EX": 5.20,
    "AURA.EX": 14.50,
    "KVAR.EX": 11.80,
    "FJORD-B.EX": 270.0,
    "ATLS.EX": 225.0,
    "NWBIO.EX": 415.0,
    "NORD.ETF": 50.0,
    "SAGA.EX": 21.40,
    "LUMI.EX": 18.75,
}
# Total return over the two years, before the last close is fixed.
STORY = {
    "PTEL.EX": 1.20,  # the winner: new network contracts
    "AURA.EX": -0.45,  # the loser: lower power prices
    "KVAR.EX": 0.25,
    "FJORD-B.EX": 0.05,
    "ATLS.EX": -0.10,
    "NWBIO.EX": 0.60,  # the swinger: trial news both ways
    "NORD.ETF": 0.18,
    "SAGA.EX": 0.08,
    "LUMI.EX": -0.15,
}
# Daily volatility of each name's own noise, and its sensitivity to the market.
SIGMA = {
    "PTEL.EX": 0.022,
    "AURA.EX": 0.018,
    "KVAR.EX": 0.013,
    "FJORD-B.EX": 0.016,
    "ATLS.EX": 0.017,
    "NWBIO.EX": 0.045,
    "NORD.ETF": 0.006,
    "SAGA.EX": 0.011,
    "LUMI.EX": 0.020,
}
BETA = {
    "PTEL.EX": 1.1,
    "AURA.EX": 0.8,
    "KVAR.EX": 1.0,
    "FJORD-B.EX": 1.1,
    "ATLS.EX": 1.2,
    "NWBIO.EX": 0.9,
    "NORD.ETF": 1.0,
    "SAGA.EX": 0.6,
    "LUMI.EX": 1.0,
}
MARKET_SIGMA = 0.011
SELL_OFF = (date(2026, 3, 23), 12, -0.016)  # start, business days, daily move
RECOVERY = (date(2026, 4, 9), 30, 0.0065)
END_FX = {"USD": 0.92, "SEK": 0.088}
FX_SIGMA = {"USD": 0.004, "SEK": 0.003}


def business_days(start: date, end: date) -> list[date]:
    days: list[date] = []
    cursor = start
    while cursor <= end:
        if cursor.weekday() < 5:
            days.append(cursor)
        cursor += timedelta(days=1)
    return days


def market_moves(days: list[date], rng: random.Random) -> list[float]:
    moves = [rng.gauss(0.0, MARKET_SIGMA) for _ in days]
    for start, length, step in (SELL_OFF, RECOVERY):
        first = next(index for index, day in enumerate(days) if day >= start)
        for index in range(first, min(first + length, len(days))):
            moves[index] += step
    return moves


def price_rows(days: list[date], rng: random.Random) -> list[str]:
    market = market_moves(days, rng)
    rows = ["date,ticker,close"]
    for ticker, end_price in END_PRICES.items():
        own = [BETA[ticker] * move + rng.gauss(0.0, SIGMA[ticker]) for move in market]
        # Tilt every daily log return by the same amount, so the path gains
        # exactly its STORY return. The shape and the sell-off stay.
        tilt = (math.log(1.0 + STORY[ticker]) - sum(own[1:])) / (len(own) - 1)
        level = 0.0
        logs = [0.0]
        for move in own[1:]:
            level += move + tilt
            logs.append(level)
        scale = end_price / math.exp(logs[-1])
        closes = [round(math.exp(value) * scale, 4) for value in logs]
        closes[-1] = end_price
        for day, close in zip(days, closes, strict=True):
            rows.append(f"{day.isoformat()},{ticker},{close:.4f}")
    return rows


def fx_rows(days: list[date], rng: random.Random) -> list[str]:
    rows = ["date,currency,eur_per_unit"]
    for currency, end_rate in END_FX.items():
        logs = [0.0]
        for _ in days[1:]:
            logs.append(logs[-1] + rng.gauss(0.0, FX_SIGMA[currency]))
        scale = end_rate / math.exp(logs[-1])
        rates = [round(math.exp(value) * scale, 6) for value in logs]
        rates[-1] = end_rate
        for day, rate in zip(days, rates, strict=True):
            rows.append(f"{day.isoformat()},{currency},{rate:.6f}")
    return rows


def gauge_rows(days: list[date]) -> list[str]:
    """Made-up market series for the sentiment gauge. Not real index levels."""

    rng = random.Random(SEED + 7)
    rows: list[str] = []
    specs = (
        ("DEMO.SPX", 4800.0, 0.008),
        ("DEMO.EW", 100.0, 0.007),
        ("DEMO.CW", 100.0, 0.008),
        ("DEMO.VIX", 16.0, 0.04),
    )
    for ticker, start, sigma in specs:
        level = start
        closes = [level]
        for _ in days[1:]:
            level = max(1.0, level * math.exp(rng.gauss(0.0002, sigma)))
            closes.append(level)
        # End on round made-up levels so the demo gauge is stable to read.
        target = {"DEMO.SPX": 5100.0, "DEMO.EW": 104.0, "DEMO.CW": 102.0, "DEMO.VIX": 18.5}[ticker]
        scale = target / closes[-1]
        for day, close in zip(days, closes, strict=True):
            rows.append(f"{day.isoformat()},{ticker},{close * scale:.4f}")
    return rows


def main() -> None:
    rng = random.Random(SEED)
    days = business_days(START, END)
    root = Path(__file__).resolve().parents[1] / "examples" / "market"
    root.mkdir(parents=True, exist_ok=True)
    prices = price_rows(days, rng)
    prices.extend(gauge_rows(days))
    (root / "prices.csv").write_text("\n".join(prices) + "\n", encoding="utf-8")
    (root / "fx.csv").write_text("\n".join(fx_rows(days, rng)) + "\n", encoding="utf-8")
    print(f"wrote {len(days)} business days to {root}")


if __name__ == "__main__":
    main()
