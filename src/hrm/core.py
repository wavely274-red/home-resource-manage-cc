"""业务计算：下次付费日、到期日、预计支出、预算执行、提醒事件。

字段语义（详见 docs/设计.md）：
- next_payment：下一次应付日期。auto_renew 的资产过期后自动按周期顺延；
  非自动续费的资产过期即视为「逾期未付」，需 `hrm pay` 记账后才会推进。
- end_date：合同 / 保障 / 证件到期日（续约决策点）。auto_renew 时按周期顺延；
  非自动续费时到期需人工续约（`hrm pay` 会同步顺延），预算仍按「会续约」推算。
- pay_until：缴费截止日（如保险 20 年缴费期），之后不再产生付费，但保障可继续。
  确定不再续约的合同，请填 pay_until 或把 status 改为 cancelled。
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from datetime import date, timedelta

from hrm.dates import first_on_or_after, occurrences
from hrm.vault import Asset, Budget, Config

ACTIVE = "active"


def _payment_stop(a: Asset) -> date | None:
    return a.pay_until


def next_due(a: Asset, today: date) -> date | None:
    if a.status != ACTIVE:
        return None
    if a.cycle.once:
        return a.next_payment
    if a.next_payment is None:
        if a.start_date is None:
            return None
        due = first_on_or_after(a.start_date, a.cycle, today)
    elif a.next_payment >= today or not a.auto_renew:
        due = a.next_payment
    else:
        due = first_on_or_after(a.next_payment, a.cycle, today)
    stop = _payment_stop(a)
    if due is None or (stop and due > stop):
        return None
    return due


def expiry(a: Asset, today: date) -> date | None:
    if a.status != ACTIVE or a.end_date is None:
        return None
    if a.end_date < today and a.auto_renew and not a.cycle.once:
        return first_on_or_after(a.end_date, a.cycle, today)
    return a.end_date


def projected_payments(a: Asset, lo: date, hi: date, today: date) -> list[date]:
    """在 [lo, hi] 内按周期推算的付费日（假定按时缴费）。"""
    anchor = a.next_payment or a.start_date
    if anchor is None:
        return []
    upper = hi
    if a.status == ACTIVE:
        pass
    elif a.status == "paused":
        upper = min(upper, today - timedelta(days=1))
    else:
        stop = a.cancel_date or a.end_date
        if stop is None:
            return []
        upper = min(upper, stop)
    if (stop := _payment_stop(a)) is not None:
        upper = min(upper, stop)
    lower = max(lo, a.start_date) if a.start_date else lo
    return occurrences(anchor, a.cycle, lower, upper)


def cost_base(a: Asset, cfg: Config) -> float:
    return cfg.to_base(a.cost, a.currency)


def monthly_cost(a: Asset, cfg: Config, today: date) -> float:
    """月均成本（基础币种）。一次性支出不计入月均。"""
    if a.status != ACTIVE or a.cycle.once:
        return 0.0
    if (stop := _payment_stop(a)) and stop < today:
        return 0.0
    return cost_base(a, cfg) * a.cycle.per_year / 12


# ---------------------------------------------------------------- events


@dataclass
class Event:
    date: date
    kind: str  # payment | expiry
    asset: Asset
    amount: float  # 基础币种

    def days_from(self, today: date) -> int:
        return (self.date - today).days

    @property
    def kind_label(self) -> str:
        return "付费" if self.kind == "payment" else "到期"


def upcoming_events(
    assets: list[Asset], cfg: Config, today: date, days: int, expiry_days: int | None = None
) -> list[Event]:
    """未来 days 天内的付费 + 未来 expiry_days 天（或资产自身提醒天数）内的到期，含已逾期项。"""
    horizon = today + timedelta(days=days)
    expiry_days = days if expiry_days is None else expiry_days
    events: list[Event] = []
    for a in assets:
        if a.status != ACTIVE:
            continue
        due = next_due(a, today)
        if due is not None:
            amount = cost_base(a, cfg)
            if due < today:
                events.append(Event(due, "payment", a, amount))
            stop = _payment_stop(a)
            hi = min(horizon, stop) if stop else horizon
            for d in occurrences(due, a.cycle, max(due, today), hi):
                events.append(Event(d, "payment", a, amount))
        exp = expiry(a, today)
        if exp is not None and exp <= today + timedelta(days=max(expiry_days, a.remind_days)):
            # 到期日与付费日重合时（如自动续费的会员），只显示付费事件即可
            if not (a.auto_renew and any(e.asset is a and e.date == exp for e in events)):
                events.append(Event(exp, "expiry", a, 0.0))
    events.sort(key=lambda e: (e.date, e.kind, e.asset.name))
    return events


def reminders(assets: list[Asset], cfg: Config, today: date) -> list[Event]:
    """今天需要提醒的事件：各资产按自身 remind_days 判断，逾期项总是提醒。"""
    out = []
    for e in upcoming_events(assets, cfg, today, days=366, expiry_days=0):
        if e.date < today or e.days_from(today) <= e.asset.remind_days:
            out.append(e)
    return out


# ---------------------------------------------------------------- budget


@dataclass
class BudgetRow:
    category: str
    budget: float | None
    projected: float  # 全年预计
    to_date: float  # 截至今天按计划应已支出
    recorded: float  # 付款记录中实际记账

    @property
    def usage(self) -> float | None:
        if not self.budget:
            return None
        return self.projected / self.budget


def budget_rows(assets: list[Asset], cfg: Config, year: int, today: date, budget: Budget | None) -> list[BudgetRow]:
    lo, hi = date(year, 1, 1), date(year, 12, 31)
    projected: dict[str, float] = defaultdict(float)
    to_date: dict[str, float] = defaultdict(float)
    recorded: dict[str, float] = defaultdict(float)
    for a in assets:
        cat = a.budget_category or "未分类"
        amount = cost_base(a, cfg)
        for d in projected_payments(a, lo, hi, today):
            projected[cat] += amount
            if d <= today:
                to_date[cat] += amount
        for p in a.payments:
            if p.date.year == year:
                recorded[cat] += cfg.to_base(p.amount, a.currency)
    cats = list(budget.categories) if budget else []
    cats += sorted(c for c in set(projected) | set(recorded) if c not in cats)
    return [
        BudgetRow(
            category=c,
            budget=budget.categories.get(c) if budget else None,
            projected=projected.get(c, 0.0),
            to_date=to_date.get(c, 0.0),
            recorded=recorded.get(c, 0.0),
        )
        for c in cats
    ]


def monthly_cashflow(assets: list[Asset], cfg: Config, year: int, today: date) -> dict[int, list[tuple[date, Asset, float]]]:
    """按月份列出全年每笔预计付费，用于「付费时间」视图。"""
    out: dict[int, list[tuple[date, Asset, float]]] = {m: [] for m in range(1, 13)}
    for a in assets:
        amount = cost_base(a, cfg)
        if amount <= 0:
            continue
        for d in projected_payments(a, date(year, 1, 1), date(year, 12, 31), today):
            out[d.month].append((d, a, amount))
    for items in out.values():
        items.sort(key=lambda x: x[0])
    return out
