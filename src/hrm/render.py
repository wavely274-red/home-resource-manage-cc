"""终端表格与金额格式化（处理中文双宽字符对齐）。"""

from __future__ import annotations

import unicodedata

SYMBOLS = {"CNY": "¥", "USD": "$", "HKD": "HK$", "EUR": "€", "JPY": "JP¥", "GBP": "£"}


def money(amount: float, currency: str = "CNY") -> str:
    sym = SYMBOLS.get(currency.upper(), currency.upper() + " ")
    return f"{sym}{amount:,.2f}"


def width(text: str) -> int:
    return sum(2 if unicodedata.east_asian_width(ch) in "WF" else 1 for ch in text)


def _pad(text: str, w: int, right: bool) -> str:
    gap = " " * (w - width(text))
    return gap + text if right else text + gap


def table(headers: list[str], rows: list[list[str]], right: set[int] | None = None) -> str:
    right = right or set()
    cells = [[str(c) for c in r] for r in rows]
    widths = [max([width(h)] + [width(r[i]) for r in cells]) for i, h in enumerate(headers)]
    lines = [
        "  ".join(_pad(h, widths[i], i in right) for i, h in enumerate(headers)),
        "  ".join("-" * w for w in widths),
    ]
    lines += ["  ".join(_pad(c, widths[i], i in right) for i, c in enumerate(r)) for r in cells]
    return "\n".join(lines)


def md_table(headers: list[str], rows: list[list[str]], right: set[int] | None = None) -> str:
    right = right or set()
    esc = lambda s: str(s).replace("|", "\\|")  # noqa: E731
    out = ["| " + " | ".join(headers) + " |", "| " + " | ".join("---:" if i in right else "---" for i in range(len(headers))) + " |"]
    out += ["| " + " | ".join(esc(c) for c in r) + " |" for r in rows]
    return "\n".join(out)


def relative_days(n: int) -> str:
    if n == 0:
        return "今天"
    if n == 1:
        return "明天"
    if n < 0:
        return f"已逾期 {-n} 天"
    return f"{n} 天后"


def bar(ratio: float | None, size: int = 10) -> str:
    if ratio is None:
        return ""
    filled = min(size, round(ratio * size))
    return "█" * filled + "░" * (size - filled)
