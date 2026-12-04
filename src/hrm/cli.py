"""命令行入口：hrm <命令>。"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from datetime import date
from pathlib import Path

import yaml

from hrm import core, ops
from hrm.dates import coerce_date
from hrm.ics import build_ics
from hrm.render import bar, money, relative_days, table
from hrm.report import build_report
from hrm.vault import REPORT_DIR, STATUS_LABELS, Vault


def _today(args) -> date:
    return coerce_date(args.today) if args.today else date.today()


# ---------------------------------------------------------------- commands


def cmd_list(vault: Vault, args) -> int:
    today, cfg = _today(args), vault.config
    assets = vault.assets
    if args.category:
        assets = [a for a in assets if args.category in (a.category, a.budget_category)]
    if not args.all:
        assets = [a for a in assets if a.status == "active"]
    assets = sorted(assets, key=lambda a: (a.category, core.next_due(a, today) or date.max, a.name))
    rows = []
    for a in assets:
        due, exp = core.next_due(a, today), core.expiry(a, today)
        rows.append([
            a.name, a.category, STATUS_LABELS[a.status], money(a.cost, a.currency), a.cycle.label,
            f"{due}" + (" ⚠逾期" if due and due < today else "") if due else "—",
            str(exp) if exp else "—",
            money(core.monthly_cost(a, cfg, today), cfg.base_currency),
            "是" if a.auto_renew else "",
        ])
    print(table(["名称", "分类", "状态", "费用", "周期", "下次付费", "到期", "月均", "自动续费"], rows, right={3, 7}))
    total = sum(core.monthly_cost(a, cfg, today) for a in assets)
    print(f"\n共 {len(assets)} 项，月均 {money(total, cfg.base_currency)}，年化 {money(total * 12, cfg.base_currency)}")
    return 0


def cmd_upcoming(vault: Vault, args) -> int:
    today, cfg = _today(args), vault.config
    days = args.days or cfg.report_horizon_days
    events = core.upcoming_events(vault.assets, cfg, today, days, args.expiry_days or cfg.expiry_horizon_days)
    if not events:
        print(f"未来 {days} 天没有付费或到期事项。")
        return 0
    rows = [[
        str(e.date), relative_days(e.days_from(today)), e.kind_label, e.asset.name, e.asset.category,
        money(e.asset.cost, e.asset.currency) if e.kind == "payment" else "",
        ("自动" if e.asset.auto_renew else "手动") if e.kind == "payment" else ("会续期" if e.asset.auto_renew else "需处理"),
        e.asset.payment_method if e.kind == "payment" else "",
    ] for e in events]
    print(table(["日期", "距今", "类型", "名称", "分类", "金额", "方式", "付款方式"], rows, right={5}))
    pay_total = sum(e.amount for e in events if e.kind == "payment" and e.date >= today)
    print(f"\n未来 {days} 天预计付费合计 {money(pay_total, cfg.base_currency)}")
    return 0


def cmd_budget(vault: Vault, args) -> int:
    today, cfg = _today(args), vault.config
    year = args.year or today.year
    budget = vault.budgets().get(year)
    if budget is None:
        print(f"⚠ 未找到 {year} 年预算笔记（预算/ 下 type: budget, year: {year}），仅显示预计支出。\n")
    rows = core.budget_rows(vault.assets, cfg, year, today, budget)
    cur = cfg.base_currency
    print(table(
        ["预算分类", "预算", "全年预计", "截至今日", "已记账", "使用率", ""],
        [[r.category, money(r.budget, cur) if r.budget else "—", money(r.projected, cur), money(r.to_date, cur),
          money(r.recorded, cur), f"{r.usage:.0%}" if r.usage is not None else "—",
          bar(r.usage) + (" 超支" if (r.usage or 0) > 1 else "")] for r in rows],
        right={1, 2, 3, 4, 5},
    ))
    proj = sum(r.projected for r in rows)
    line = f"\n{year} 年预计总支出 {money(proj, cur)}"
    if budget:
        total = budget.effective_total
        line += f" / 预算 {money(total, cur)}（{proj / total:.0%}）" if total else ""
    print(line)
    if args.months:
        print()
        flow = core.monthly_cashflow(vault.assets, cfg, year, today)
        print(table(["月份", "金额", "明细"], [
            [f"{m}月", money(sum(x[2] for x in items), cur), "、".join(f"{d.day}日{a.name}" for d, a, _ in items)]
            for m, items in flow.items()
        ], right={1}))
    return 0


def cmd_check(vault: Vault, args) -> int:
    problems = [(a, msg) for a in vault.assets for msg in a.issues]
    budgets = vault.budgets()
    known = {c for b in budgets.values() for c in b.categories}
    if known:
        for a in vault.assets:
            if a.status == "active" and a.cost > 0 and a.budget_category not in known:
                problems.append((a, f"budget_category {a.budget_category!r} 不在任何年度预算中"))
    for a, msg in problems:
        print(f"• {a.rel}: {msg}")
    print(f"\n检查 {len(vault.assets)} 项资产、{len(budgets)} 份预算：{'发现 %d 个问题' % len(problems) if problems else '没有问题 ✓'}")
    return 1 if problems and args.strict else 0


def cmd_report(vault: Vault, args) -> int:
    today = _today(args)
    if args.sync:
        ops.sync(vault, today)
    text = build_report(vault, today)
    out = Path(args.output) if args.output else vault.root / REPORT_DIR / "资产报告.md"
    if args.stdout:
        print(text)
        return 0
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(text, encoding="utf-8")
    print(f"已生成报告：{out}")
    return 0


def cmd_sync(vault: Vault, args) -> int:
    changes = ops.sync(vault, _today(args), args.dry_run)
    for c in changes:
        print(("[预览] " if args.dry_run else "") + c)
    print(f"\n{'将更新' if args.dry_run else '已更新'} {len(changes)} 处" if changes else "所有资产已是最新。")
    return 0


def cmd_pay(vault: Vault, args) -> int:
    a = vault.find_asset(args.name)
    msg = ops.pay(
        vault, a, _today(args), paid_on=coerce_date(args.date) if args.date else None,
        amount=args.amount, note=args.note or "", extend=not args.no_extend,
    )
    print(f"✓ {msg}")
    return 0


def cmd_new(vault: Vault, args) -> int:
    fields = {}
    for item in args.set or []:
        key, sep, raw = item.partition("=")
        if not sep:
            raise ops.OpError(f"--set 格式应为 key=value: {item}")
        fields[key.strip()] = yaml.safe_load(raw) if raw.strip() else None
    rel = ops.create(vault, args.kind, args.name, _today(args), category=args.category, fields=fields)
    print(f"已创建：{rel}")
    return 0


def cmd_ics(vault: Vault, args) -> int:
    text = build_ics(vault.assets, vault.config, _today(args), days=args.days)
    out = Path(args.output) if args.output else vault.root / REPORT_DIR / "家庭资产.ics"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_bytes(text.encode("utf-8"))
    print(f"已导出日历：{out}")
    return 0


def cmd_notify(vault: Vault, args) -> int:
    today = _today(args)
    events = core.reminders(vault.assets, vault.config, today)
    if not events:
        print("今天没有需要提醒的事项。")
        return 0
    lines = []
    for e in events:
        what = f"付费 {money(e.asset.cost, e.asset.currency)}" if e.kind == "payment" else "到期"
        auto = "（自动扣费）" if e.kind == "payment" and e.asset.auto_renew else ""
        lines.append(f"{e.asset.name} {relative_days(e.days_from(today))}{what}{auto}")
    print("\n".join(lines))
    if args.macos and sys.platform == "darwin":
        body = "；".join(lines[:5]) + (f" 等 {len(lines)} 项" if len(lines) > 5 else "")
        script = f"display notification {json.dumps(body, ensure_ascii=False)} with title \"家庭资产提醒\""
        subprocess.run(["osascript", "-e", script], check=False)
    return 0


def cmd_export(vault: Vault, args) -> int:
    today = _today(args)
    data = [ops.asset_dict(a, vault, today) for a in vault.assets]
    print(json.dumps({"today": today.isoformat(), "base_currency": vault.config.base_currency, "assets": data},
                     ensure_ascii=False, indent=2, default=str))
    return 0


def cmd_serve(vault: Vault, args) -> int:
    from hrm.server import serve

    serve(vault.root, host=args.host, port=args.port, today=coerce_date(args.today) if args.today else None,
          open_browser=args.open)
    return 0


# ---------------------------------------------------------------- parser


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="hrm", description="家庭资产管理（Obsidian 知识库）")
    p.add_argument("--vault", help="知识库路径（默认 $HRM_VAULT 或 ./vault）")
    p.add_argument("--today", help="以指定日期为「今天」计算（YYYY-MM-DD），便于预演")
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("list", aliases=["ls"], help="列出资产")
    s.add_argument("-c", "--category", help="按分类或预算分类筛选")
    s.add_argument("-a", "--all", action="store_true", help="包含已取消/过期/暂停的资产")
    s.set_defaults(func=cmd_list)

    s = sub.add_parser("upcoming", aliases=["up"], help="即将付费与到期")
    s.add_argument("-d", "--days", type=int, help="付费查看天数（默认读配置）")
    s.add_argument("-e", "--expiry-days", type=int, help="到期查看天数（默认读配置）")
    s.set_defaults(func=cmd_upcoming)

    s = sub.add_parser("budget", help="年度预算执行")
    s.add_argument("-y", "--year", type=int)
    s.add_argument("-m", "--months", action="store_true", help="同时显示按月付费日历")
    s.set_defaults(func=cmd_budget)

    s = sub.add_parser("check", help="校验笔记数据")
    s.add_argument("--strict", action="store_true", help="有问题时返回非 0 退出码")
    s.set_defaults(func=cmd_check)

    s = sub.add_parser("report", help="生成 Markdown 报告到知识库")
    s.add_argument("-o", "--output")
    s.add_argument("--stdout", action="store_true")
    s.add_argument("--sync", action="store_true", help="生成前先执行 sync")
    s.set_defaults(func=cmd_report)

    s = sub.add_parser("sync", help="把自动续费的付费日/到期日顺延写回笔记，标记已过期资产")
    s.add_argument("-n", "--dry-run", action="store_true")
    s.set_defaults(func=cmd_sync)

    s = sub.add_parser("pay", help="记一笔付款并推进下次付费日")
    s.add_argument("name")
    s.add_argument("--amount", type=float, help="实付金额（默认为 cost）")
    s.add_argument("--date", help="付款日期（默认今天）")
    s.add_argument("--note", help="备注")
    s.add_argument("--no-extend", action="store_true", help="不要顺延 end_date（默认续费即视为续约，到期日顺延一个周期）")
    s.set_defaults(func=cmd_pay)

    s = sub.add_parser("new", help="从模板新建资产笔记")
    s.add_argument("kind", help="模板类型：订阅 / 保险 / 其他（使用通用模板，并作为分类）")
    s.add_argument("name")
    s.add_argument("-c", "--category", help="覆盖分类（决定存放目录）")
    s.add_argument("-s", "--set", action="append", metavar="KEY=VALUE", help="预填字段，可重复")
    s.set_defaults(func=cmd_new)

    s = sub.add_parser("ics", help="导出日历文件 (.ics)")
    s.add_argument("-o", "--output")
    s.add_argument("-d", "--days", type=int, default=400)
    s.set_defaults(func=cmd_ics)

    s = sub.add_parser("notify", help="输出今天该提醒的事项（--macos 发送系统通知）")
    s.add_argument("--macos", action="store_true")
    s.set_defaults(func=cmd_notify)

    s = sub.add_parser("export", help="导出 JSON（供脚本或本地大模型使用）")
    s.set_defaults(func=cmd_export)

    s = sub.add_parser("serve", help="启动本地 Web 面板（读写同一个知识库）")
    s.add_argument("--host", default="127.0.0.1")
    s.add_argument("-p", "--port", type=int, default=8787)
    s.add_argument("--open", action="store_true", help="启动后打开浏览器")
    s.set_defaults(func=cmd_serve)
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    vault = Vault.locate(args.vault)
    try:
        return args.func(vault, args) or 0
    except ops.OpError as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
