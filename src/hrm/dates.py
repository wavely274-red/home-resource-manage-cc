"""付费周期解析与日期推算。

周期统一表示为 (months, days)：按月推算时以锚点日为基准逐次加月（月末自动收敛，
例如 1-31 → 2-28 → 3-31），避免逐期累加带来的漂移。
"""

from __future__ import annotations

import calendar
import re
from dataclasses import dataclass
from datetime import date, datetime, timedelta


@dataclass(frozen=True)
class Cycle:
    months: int = 0
    days: int = 0

    @property
    def once(self) -> bool:
        return self.months == 0 and self.days == 0

    def shift(self, anchor: date, k: int) -> date:
        """锚点向前/后推 k 个周期。"""
        if self.months:
            return add_months(anchor, self.months * k)
        return anchor + timedelta(days=self.days * k)

    @property
    def per_year(self) -> float:
        if self.months:
            return 12 / self.months
        if self.days:
            return 365 / self.days
        return 0.0

    @property
    def label(self) -> str:
        if self.once:
            return "一次性"
        named = {
            (0, 7): "每周", (0, 14): "每两周", (1, 0): "每月", (2, 0): "每两月",
            (3, 0): "每季度", (6, 0): "每半年", (12, 0): "每年", (24, 0): "每两年",
        }
        if (self.months, self.days) in named:
            return named[(self.months, self.days)]
        if self.months:
            return f"每{self.months}个月"
        return f"每{self.days}天"


ONCE = Cycle()

_ALIASES = {
    "once": ONCE, "一次性": ONCE, "买断": ONCE,
    "weekly": Cycle(days=7), "每周": Cycle(days=7),
    "biweekly": Cycle(days=14), "每两周": Cycle(days=14),
    "monthly": Cycle(months=1), "每月": Cycle(months=1), "月付": Cycle(months=1),
    "bimonthly": Cycle(months=2), "每两月": Cycle(months=2),
    "quarterly": Cycle(months=3), "每季度": Cycle(months=3), "季付": Cycle(months=3),
    "semiannual": Cycle(months=6), "每半年": Cycle(months=6),
    "yearly": Cycle(months=12), "annual": Cycle(months=12), "每年": Cycle(months=12), "年付": Cycle(months=12),
    "biennial": Cycle(months=24), "每两年": Cycle(months=24),
}

_PATTERN = re.compile(r"^(\d+)\s*(d|w|m|y|天|周|个月|月|年)$", re.I)


def parse_cycle(value: object) -> Cycle:
    """解析周期字段。支持英文/中文别名，以及 `3m`、`2y`、`10d`、`6个月` 等写法。"""
    text = str(value or "").strip()
    if not text:
        raise ValueError("周期为空")
    key = text.lower()
    if key in _ALIASES:
        return _ALIASES[key]
    m = _PATTERN.match(text)
    if not m:
        raise ValueError(f"无法识别的周期: {text!r}")
    n, unit = int(m.group(1)), m.group(2).lower()
    if n <= 0:
        raise ValueError(f"周期必须为正数: {text!r}")
    if unit in ("d", "天"):
        return Cycle(days=n)
    if unit in ("w", "周"):
        return Cycle(days=7 * n)
    if unit in ("m", "个月", "月"):
        return Cycle(months=n)
    return Cycle(months=12 * n)


def add_months(d: date, n: int) -> date:
    y, m = divmod(d.month - 1 + n, 12)
    year, month = d.year + y, m + 1
    day = min(d.day, calendar.monthrange(year, month)[1])
    return date(year, month, day)


def _start_index(anchor: date, cycle: Cycle, lo: date) -> int:
    """返回一个保证 shift(anchor, k) < lo 的 k，作为向后扫描的起点。"""
    if cycle.months:
        diff = (lo.year - anchor.year) * 12 + lo.month - anchor.month
        return diff // cycle.months - 1
    return (lo - anchor).days // cycle.days - 1


def occurrences(anchor: date, cycle: Cycle, lo: date, hi: date) -> list[date]:
    """锚点所在周期网格上落在 [lo, hi] 内的所有日期。"""
    if lo > hi:
        return []
    if cycle.once:
        return [anchor] if lo <= anchor <= hi else []
    out: list[date] = []
    k = _start_index(anchor, cycle, lo)
    while True:
        d = cycle.shift(anchor, k)
        if d > hi:
            return out
        if d >= lo:
            out.append(d)
        k += 1


def first_on_or_after(anchor: date, cycle: Cycle, day: date) -> date | None:
    if cycle.once:
        return anchor if anchor >= day else None
    k = _start_index(anchor, cycle, day)
    while (d := cycle.shift(anchor, k)) < day:
        k += 1
    return d


def coerce_date(value: object) -> date | None:
    """YAML 里的日期可能是 date、datetime 或字符串；空值返回 None，非法值抛 ValueError。"""
    if value is None or value == "":
        return None
    if isinstance(value, datetime):
        return value.date()
    if isinstance(value, date):
        return value
    text = str(value).strip()
    if not text:
        return None
    try:
        return date.fromisoformat(text.replace("/", "-"))
    except ValueError:
        raise ValueError(f"无法识别的日期: {text!r}（请使用 YYYY-MM-DD）") from None
