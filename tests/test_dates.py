from datetime import date

import pytest

from hrm.dates import Cycle, add_months, coerce_date, first_on_or_after, occurrences, parse_cycle


@pytest.mark.parametrize(
    "raw, expected",
    [
        ("monthly", Cycle(months=1)), ("每月", Cycle(months=1)), ("yearly", Cycle(months=12)),
        ("季付", Cycle(months=3)), ("3m", Cycle(months=3)), ("2y", Cycle(months=24)),
        ("10d", Cycle(days=10)), ("2w", Cycle(days=14)), ("6个月", Cycle(months=6)), ("once", Cycle()),
    ],
)
def test_parse_cycle(raw, expected):
    assert parse_cycle(raw) == expected


@pytest.mark.parametrize("raw", ["", "sometimes", "0m", "-1y"])
def test_parse_cycle_invalid(raw):
    with pytest.raises(ValueError):
        parse_cycle(raw)


def test_add_months_clamps_month_end():
    assert add_months(date(2026, 1, 31), 1) == date(2026, 2, 28)
    assert add_months(date(2028, 1, 31), 1) == date(2028, 2, 29)
    assert add_months(date(2026, 11, 15), 3) == date(2027, 2, 15)
    assert add_months(date(2026, 3, 15), -3) == date(2025, 12, 15)


def test_monthly_grid_does_not_drift_after_short_month():
    # 以 1-31 为锚点，3 月仍应是 31 日，而不是被 2 月拉到 28 日
    got = occurrences(date(2026, 1, 31), Cycle(months=1), date(2026, 1, 1), date(2026, 4, 30))
    assert got == [date(2026, 1, 31), date(2026, 2, 28), date(2026, 3, 31), date(2026, 4, 30)]


def test_occurrences_backwards_and_forwards_from_anchor():
    got = occurrences(date(2026, 12, 8), Cycle(months=1), date(2026, 1, 1), date(2026, 12, 31))
    assert len(got) == 12 and got[0] == date(2026, 1, 8)


def test_occurrences_by_days():
    got = occurrences(date(2026, 1, 1), Cycle(days=14), date(2026, 1, 10), date(2026, 2, 10))
    assert got == [date(2026, 1, 15), date(2026, 1, 29)]


def test_first_on_or_after():
    assert first_on_or_after(date(2026, 1, 8), Cycle(months=1), date(2026, 12, 3)) == date(2026, 12, 8)
    assert first_on_or_after(date(2026, 1, 8), Cycle(months=1), date(2026, 12, 8)) == date(2026, 12, 8)
    assert first_on_or_after(date(2026, 1, 8), Cycle(), date(2026, 12, 8)) is None


def test_coerce_date():
    assert coerce_date("2026/12/03") == date(2026, 12, 3)
    assert coerce_date(None) is None
    with pytest.raises(ValueError):
        coerce_date("下个月")
