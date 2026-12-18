"""Return periods for the dashboard."""

from datetime import date

from investment_signals.plugins.investing.models import Bar
from investment_signals.web import periods


def test_parse_and_start_dates() -> None:
    today = date(2026, 12, 18)
    assert periods.parse("YTD").code == "ytd"
    assert periods.parse("nonsense").code == periods.DEFAULT
    assert periods.start_of(periods.parse("ytd"), today) == date(2026, 1, 1)
    assert periods.start_of(periods.parse("1m"), today) == date(2026, 11, 18)
    assert periods.start_of(periods.parse("2y"), today) == date(2024, 12, 18)


def test_trim_keeps_the_last_close_before_the_start() -> None:
    bars = [Bar(date(2026, 11, day), float(day)) for day in (10, 14, 17, 20)]
    trimmed = periods.trim(bars, date(2026, 11, 15))
    assert [bar.date.day for bar in trimmed] == [14, 17, 20]
    assert periods.trim(bars, date(2026, 11, 1)) == bars


def test_label_says_when_the_history_is_shorter() -> None:
    six = periods.parse("6m")
    assert periods.label(six, date(2026, 6, 19), date(2026, 6, 18)) == (
        "Change, 6 months",
        "Since 19 Jun 2026",
    )
    assert periods.label(six, date(2026, 9, 1), date(2026, 6, 18))[1] == (
        "Since 1 Sep 2026, the first saved price"
    )
