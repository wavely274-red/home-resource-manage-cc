"""生成写回知识库的 Markdown 报告（无需 Dataview 插件也能在 Obsidian 中查看）。"""

from __future__ import annotations

from collections import defaultdict
from datetime import date, datetime

from hrm import core
from hrm.render import bar, md_table, money, relative_days
from hrm.vault import STATUS_LABELS, Asset, Vault


def link(a: Asset) -> str:
    return f"[[{a.path.with_suffix('').as_posix()}|{a.name}]]"


def build_report(vault: Vault, today: date) -> str:
    cfg, assets = vault.config, vault.assets
    cur = cfg.base_currency
    year = today.year
    budget = vault.budgets().get(year)
    active = [a for a in assets if a.status == "active"]
    events = core.upcoming_events(assets, cfg, today, cfg.report_horizon_days, cfg.expiry_horizon_days)
    overdue = [e for e in events if e.date < today and e.kind == "payment"]
    pays = [e for e in events if e.date >= today and e.kind == "payment"]
    expiries = [e for e in events if e.kind == "expiry"]
    rows = core.budget_rows(assets, cfg, year, today, budget)
    monthly = sum(core.monthly_cost(a, cfg, today) for a in assets)
    projected = sum(r.projected for r in rows)

    out = [
        "---",
        "type: report",
        f"generated: {datetime.now():%Y-%m-%d %H:%M}",
        "---",
        "",
        "# 家庭资产报告",
        "",
        f"> [!info] 由 `hrm report` 于 {datetime.now():%Y-%m-%d %H:%M} 自动生成（基准日 {today}），手动修改会被覆盖。",
        "",
        "## 概览",
        "",
        md_table(
            ["指标", "数值"],
            [
                ["生效中资产", f"{len(active)} 项"],
                ["月均固定支出", money(monthly, cur)],
                ["年化固定支出", money(monthly * 12, cur)],
                [f"{year} 年预计总支出", money(projected, cur)],
                [f"{year} 年预算", money(budget.effective_total, cur) if budget else "未设置"],
                ["逾期未付", f"{len(overdue)} 项"],
            ],
        ),
        "",
    ]

    if overdue:
        out += ["## ⚠️ 逾期未付", "", md_table(
            ["名称", "应付日", "逾期", "金额", "付款方式"],
            [[link(e.asset), str(e.date), relative_days(e.days_from(today)), money(e.asset.cost, e.asset.currency), e.asset.payment_method] for e in overdue],
        ), "", "付款后运行 `hrm pay <名称>` 记账并推进下次付费日。", ""]

    out += [f"## 未来 {cfg.report_horizon_days} 天付费", ""]
    if pays:
        out += [md_table(
            ["日期", "距今", "名称", "金额", "自动续费", "付款方式"],
            [[str(e.date), relative_days(e.days_from(today)), link(e.asset), money(e.asset.cost, e.asset.currency),
              "是" if e.asset.auto_renew else "否", e.asset.payment_method] for e in pays],
        ), "", f"合计：**{money(sum(e.amount for e in pays), cur)}**", ""]
    else:
        out += ["暂无。", ""]

    out += [f"## 即将到期（{cfg.expiry_horizon_days} 天内 / 各自提醒期内）", ""]
    if expiries:
        out += [md_table(
            ["到期日", "距今", "名称", "分类", "自动续费"],
            [[str(e.date), relative_days(e.days_from(today)), link(e.asset), e.asset.category, "是" if e.asset.auto_renew else "否"] for e in expiries],
        ), ""]
    else:
        out += ["暂无。", ""]

    out += [f"## {year} 年预算执行", ""]
    if not budget:
        out += [f"> [!warning] 未找到 {year} 年预算，在 `预算/` 下新建 `type: budget`、`year: {year}` 的笔记即可。", ""]
    out += [md_table(
        ["预算分类", "预算", "全年预计", "截至今日", "已记账", "使用率", ""],
        [[r.category, money(r.budget, cur) if r.budget else "—", money(r.projected, cur), money(r.to_date, cur),
          money(r.recorded, cur), f"{r.usage:.0%}" if r.usage is not None else "—",
          ("🔴 " if (r.usage or 0) > 1 else "") + bar(r.usage)] for r in rows],
        right={1, 2, 3, 4, 5},
    ), ""]

    out += [f"## {year} 年付费日历", ""]
    flow = core.monthly_cashflow(assets, cfg, year, today)
    out += [md_table(
        ["月份", "笔数", "金额", "明细"],
        [[f"{m} 月", str(len(items)), money(sum(x[2] for x in items), cur),
          "、".join(f"{d.day}日 {a.name}" for d, a, _ in items)] for m, items in flow.items()],
        right={1, 2},
    ), ""]

    by_cat: dict[str, list[Asset]] = defaultdict(list)
    for a in active:
        by_cat[a.category].append(a)
    out += ["## 按分类", "", md_table(
        ["分类", "数量", "月均", "年化"],
        [[c, str(len(items)), money(m := sum(core.monthly_cost(a, cfg, today) for a in items), cur), money(m * 12, cur)]
         for c, items in sorted(by_cat.items())],
        right={1, 2, 3},
    ), ""]

    renew = sorted((a for a in active if a.auto_renew and a.cost > 0), key=lambda a: -core.monthly_cost(a, cfg, today))
    if renew:
        out += ["## 自动续费清单（定期检查是否还需要）", "", md_table(
            ["名称", "费用", "周期", "月均", "下次扣费", "付款方式"],
            [[link(a), money(a.cost, a.currency), a.cycle.label, money(core.monthly_cost(a, cfg, today), cur),
              str(core.next_due(a, today) or "—"), a.payment_method] for a in renew],
            right={1, 3},
        ), ""]

    inactive = [a for a in assets if a.status != "active"]
    if inactive:
        out += ["## 非生效资产", "", md_table(
            ["名称", "状态", "分类"], [[link(a), STATUS_LABELS[a.status], a.category] for a in inactive]
        ), ""]

    problems = [(a, msg) for a in assets for msg in a.issues]
    if problems:
        out += ["## 数据问题", "", *[f"- {link(a)}：{msg}" for a, msg in problems], ""]
    return "\n".join(out)
