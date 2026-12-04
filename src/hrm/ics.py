"""导出 iCalendar (.ics)，可订阅到 Apple 日历 / Google 日历 / Outlook。"""

from __future__ import annotations

import hashlib
from datetime import date, datetime, timedelta, timezone

from hrm.core import upcoming_events
from hrm.render import money
from hrm.vault import Asset, Config


def _escape(text: str) -> str:
    return text.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\n", "\\n")


def _fold(line: str) -> list[str]:
    """RFC 5545：每行不超过 75 字节，续行以空格开头；不在 UTF-8 多字节字符中间截断。"""
    out, cur, size = [], "", 0
    for ch in line:
        n = len(ch.encode("utf-8"))
        limit = 75 if not out else 74
        if size + n > limit:
            out.append(cur)
            cur, size = "", 0
        cur += ch
        size += n
    out.append(cur)
    return [out[0]] + [" " + s for s in out[1:]]


def build_ics(assets: list[Asset], cfg: Config, today: date, days: int = 400) -> str:
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    lines = [
        "BEGIN:VCALENDAR",
        "VERSION:2.0",
        "PRODID:-//hrm//家庭资产管理//CN",
        "CALSCALE:GREGORIAN",
        "X-WR-CALNAME:家庭资产付费与到期",
    ]
    for e in upcoming_events(assets, cfg, today, days=days, expiry_days=days):
        a = e.asset
        uid = hashlib.sha1(f"{a.rel}|{e.kind}|{e.date}".encode()).hexdigest()
        if e.kind == "payment":
            summary = f"💳 {a.name} 付费 {money(a.cost, a.currency)}"
        else:
            summary = f"⏰ {a.name} 到期"
        desc = [f"分类：{a.category}", f"周期：{a.cycle.label}", f"笔记：{a.rel}"]
        if a.payment_method:
            desc.append(f"付款方式：{a.payment_method}")
        if a.auto_renew:
            desc.append("自动续费：是（如不需要请提前取消）")
        lines += [
            "BEGIN:VEVENT",
            f"UID:{uid}@hrm",
            f"DTSTAMP:{stamp}",
            f"DTSTART;VALUE=DATE:{e.date:%Y%m%d}",
            f"DTEND;VALUE=DATE:{e.date + timedelta(days=1):%Y%m%d}",
            f"SUMMARY:{_escape(summary)}",
            f"DESCRIPTION:{_escape(chr(10).join(desc))}",
            f"CATEGORIES:{_escape(a.category)}",
            "BEGIN:VALARM",
            "ACTION:DISPLAY",
            f"DESCRIPTION:{_escape(summary)}",
            f"TRIGGER:-P{max(a.remind_days, 0)}D",
            "END:VALARM",
            "END:VEVENT",
        ]
    lines.append("END:VCALENDAR")
    return "\r\n".join(part for line in lines for part in _fold(line)) + "\r\n"
