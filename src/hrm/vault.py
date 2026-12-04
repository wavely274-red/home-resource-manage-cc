"""读取与修改 Obsidian 知识库（vault）。

约定：
- 资产笔记位于 `资产/` 目录下（任意子目录），frontmatter 中 `type: asset`
- 预算笔记位于 `预算/` 目录下，frontmatter 中 `type: budget`
- 全局配置位于 `系统/配置.md` 的 frontmatter
- 付款流水记在资产笔记正文的 `## 付款记录` 表格中
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass, field
from datetime import date
from pathlib import Path
from typing import Any

import yaml

from hrm.dates import ONCE, Cycle, coerce_date, parse_cycle

ASSET_DIR = "资产"
BUDGET_DIR = "预算"
TEMPLATE_DIR = "模板"
REPORT_DIR = "仪表盘"
CONFIG_NOTE = "系统/配置.md"

STATUSES = ("active", "paused", "cancelled", "expired")
STATUS_LABELS = {"active": "生效中", "paused": "暂停", "cancelled": "已取消", "expired": "已过期"}

PAYMENT_HEADING = "付款记录"

_FM_RE = re.compile(r"\A---[ \t]*\r?\n(.*?)\r?\n---[ \t]*(?:\r?\n|\Z)", re.S)


# ---------------------------------------------------------------- frontmatter


def split_frontmatter(text: str) -> tuple[dict[str, Any], str]:
    m = _FM_RE.match(text)
    if not m:
        return {}, text
    data = yaml.safe_load(m.group(1)) or {}
    if not isinstance(data, dict):
        return {}, text
    return data, text[m.end():]


def format_yaml_scalar(value: object) -> str:
    if value is None:
        return ""
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, (int, float, date)):
        return str(value)
    dumped = yaml.safe_dump(value, allow_unicode=True, default_flow_style=True).strip()
    return dumped.removesuffix("\n...").strip()


def set_frontmatter_field(text: str, key: str, value: object) -> str:
    """只改动目标行，保留其余 frontmatter 的顺序与注释。"""
    m = _FM_RE.match(text)
    if not m:
        raise ValueError("笔记没有 frontmatter")
    block = m.group(1)
    rendered = format_yaml_scalar(value)
    line = f"{key}: {rendered}".rstrip()
    pattern = re.compile(rf"^{re.escape(key)}[ \t]*:.*$", re.M)
    if pattern.search(block):
        block = pattern.sub(lambda _: line, block, count=1)
    else:
        block = f"{block}\n{line}"
    return f"---\n{block}\n---\n{text[m.end():]}"


# ---------------------------------------------------------------- config


@dataclass
class Config:
    base_currency: str = "CNY"
    fx: dict[str, float] = field(default_factory=dict)
    default_remind_days: int = 7
    report_horizon_days: int = 60
    expiry_horizon_days: int = 90

    def rate(self, currency: str) -> float | None:
        cur = (currency or self.base_currency).upper()
        if cur == self.base_currency.upper():
            return 1.0
        for k, v in self.fx.items():
            if str(k).upper() == cur:
                return float(v)
        return None

    def to_base(self, amount: float, currency: str) -> float:
        rate = self.rate(currency)
        return amount * (rate if rate is not None else 1.0)


def load_config(root: Path) -> Config:
    path = root / CONFIG_NOTE
    if not path.exists():
        return Config()
    fm, _ = split_frontmatter(path.read_text(encoding="utf-8"))
    cfg = Config()
    cfg.base_currency = str(fm.get("base_currency") or cfg.base_currency).upper()
    cfg.fx = {str(k).upper(): float(v) for k, v in (fm.get("fx") or {}).items()}
    for key in ("default_remind_days", "report_horizon_days", "expiry_horizon_days"):
        if fm.get(key) is not None:
            setattr(cfg, key, int(fm[key]))
    return cfg


# ---------------------------------------------------------------- assets


@dataclass
class Payment:
    date: date
    amount: float
    note: str = ""


@dataclass
class Asset:
    path: Path
    name: str
    category: str
    status: str = "active"
    cost: float = 0.0
    currency: str = "CNY"
    cycle: Cycle = ONCE
    start_date: date | None = None
    next_payment: date | None = None
    end_date: date | None = None
    pay_until: date | None = None
    cancel_date: date | None = None
    auto_renew: bool = False
    remind_days: int = 7
    budget_category: str = ""
    payment_method: str = ""
    owner: str = ""
    provider: str = ""
    meta: dict[str, Any] = field(default_factory=dict)
    payments: list[Payment] = field(default_factory=list)
    issues: list[str] = field(default_factory=list)

    @property
    def rel(self) -> str:
        return self.path.as_posix()


def _num(value: object) -> float:
    if value is None or value == "":
        return 0.0
    if isinstance(value, (int, float)):
        return float(value)
    cleaned = re.sub(r"[^\d.\-]", "", str(value))
    if not cleaned:
        raise ValueError(f"无法识别的金额: {value!r}")
    return float(cleaned)


def parse_payments(body: str) -> list[Payment]:
    section = _payment_section(body)
    if section is None:
        return []
    start, end = section
    out: list[Payment] = []
    for line in body[start:end].splitlines():
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if not line.strip().startswith("|") or len(cells) < 2:
            continue
        try:
            d = coerce_date(cells[0])
            amount = _num(cells[1])
        except ValueError:
            continue  # 表头、分隔线或手写备注行
        if d is not None:
            out.append(Payment(d, amount, cells[2] if len(cells) > 2 else ""))
    return out


def _payment_section(body: str) -> tuple[int, int] | None:
    m = re.search(rf"^##[ \t]*{PAYMENT_HEADING}[ \t]*$", body, re.M)
    if not m:
        return None
    nxt = re.search(r"^#{1,2}[ \t]", body[m.end():], re.M)
    end = m.end() + nxt.start() if nxt else len(body)
    return m.end(), end


def append_payment_row(text: str, d: date, amount: float, note: str = "") -> str:
    row = f"| {d.isoformat()} | {amount:g} | {note} |"
    section = _payment_section(text)
    if section is None:
        sep = "" if text.endswith("\n") else "\n"
        return f"{text}{sep}\n## {PAYMENT_HEADING}\n| 日期 | 金额 | 备注 |\n| --- | --- | --- |\n{row}\n"
    start, end = section
    lines = text[start:end].split("\n")
    last_table = max((i for i, ln in enumerate(lines) if ln.strip().startswith("|")), default=None)
    if last_table is None:
        insert = ["", "| 日期 | 金额 | 备注 |", "| --- | --- | --- |", row]
        lines[1:1] = insert
    else:
        lines.insert(last_table + 1, row)
    return text[:start] + "\n".join(lines) + text[end:]


def load_asset(path: Path, root: Path, cfg: Config) -> Asset | None:
    text = path.read_text(encoding="utf-8")
    try:
        fm, body = split_frontmatter(text)
    except yaml.YAMLError as exc:
        a = Asset(path=path.relative_to(root), name=path.stem, category="?")
        a.issues.append(f"frontmatter YAML 解析失败: {exc}")
        return a
    if fm.get("type") != "asset":
        return None

    rel = path.relative_to(root)
    default_category = rel.parts[1] if len(rel.parts) > 2 else "未分类"
    a = Asset(
        path=rel,
        name=str(fm.get("name") or path.stem),
        category=str(fm.get("category") or default_category),
        meta=fm,
    )
    issues = a.issues

    status = str(fm.get("status") or "active").strip().lower()
    if status not in STATUSES:
        issues.append(f"status 非法: {status!r}（可选 {', '.join(STATUSES)}）")
        status = "active"
    a.status = status

    try:
        a.cost = _num(fm.get("cost"))
    except ValueError as exc:
        issues.append(str(exc))
    a.currency = str(fm.get("currency") or cfg.base_currency).upper()
    if cfg.rate(a.currency) is None:
        issues.append(f"币种 {a.currency} 未在 系统/配置.md 的 fx 中配置汇率，按 1:1 计算")

    raw_cycle = fm.get("cycle")
    if raw_cycle in (None, ""):
        issues.append("缺少 cycle（付费周期），按一次性处理")
    else:
        try:
            a.cycle = parse_cycle(raw_cycle)
        except ValueError as exc:
            issues.append(str(exc))

    for key in ("start_date", "next_payment", "end_date", "pay_until", "cancel_date"):
        try:
            setattr(a, key, coerce_date(fm.get(key)))
        except ValueError as exc:
            issues.append(f"{key}: {exc}")

    a.auto_renew = bool(fm.get("auto_renew"))
    try:
        a.remind_days = int(fm["remind_days"]) if fm.get("remind_days") not in (None, "") else cfg.default_remind_days
    except (TypeError, ValueError):
        issues.append(f"remind_days 非法: {fm.get('remind_days')!r}")
        a.remind_days = cfg.default_remind_days
    a.budget_category = str(fm.get("budget_category") or a.category)
    for key in ("payment_method", "owner", "provider"):
        setattr(a, key, str(fm.get(key) or ""))

    a.payments = parse_payments(body)

    if a.status == "active" and a.cost > 0 and not (a.next_payment or a.start_date):
        issues.append("生效中的付费资产缺少 next_payment / start_date，无法推算付费日")
    if not a.cycle.once and a.next_payment and not a.start_date:
        issues.append("建议填写 start_date，否则预算会假定该资产全年都在付费")
    if a.status in ("cancelled", "expired") and not (a.end_date or a.cancel_date):
        issues.append("已取消/过期的资产建议填写 cancel_date 或 end_date，以便统计当年实际成本")
    return a


# ---------------------------------------------------------------- budgets


@dataclass
class Budget:
    year: int
    path: Path
    categories: dict[str, float]
    total: float | None = None
    currency: str = "CNY"

    @property
    def effective_total(self) -> float:
        return self.total if self.total is not None else sum(self.categories.values())


# ---------------------------------------------------------------- vault


class Vault:
    def __init__(self, root: Path):
        self.root = root
        self.config = load_config(root)
        self._assets: list[Asset] | None = None

    @classmethod
    def locate(cls, explicit: str | None = None) -> "Vault":
        candidates = [explicit, os.environ.get("HRM_VAULT"), "vault", "."]
        for c in candidates:
            if not c:
                continue
            p = Path(c).expanduser().resolve()
            if (p / ASSET_DIR).is_dir() or (p / CONFIG_NOTE).exists():
                return cls(p)
            if c == explicit:
                raise SystemExit(f"不是有效的知识库目录（缺少 {ASSET_DIR}/）: {p}")
        raise SystemExit("找不到知识库：请用 --vault 指定，或设置环境变量 HRM_VAULT")

    def asset_files(self) -> list[Path]:
        base = self.root / ASSET_DIR
        return sorted(p for p in base.rglob("*.md") if not any(part.startswith(".") for part in p.parts))

    @property
    def assets(self) -> list[Asset]:
        if self._assets is None:
            loaded = (load_asset(p, self.root, self.config) for p in self.asset_files())
            self._assets = [a for a in loaded if a is not None]
        return self._assets

    def budgets(self) -> dict[int, Budget]:
        out: dict[int, Budget] = {}
        base = self.root / BUDGET_DIR
        if not base.is_dir():
            return out
        for p in sorted(base.rglob("*.md")):
            fm, _ = split_frontmatter(p.read_text(encoding="utf-8"))
            if fm.get("type") != "budget" or not fm.get("year"):
                continue
            cats = {str(k): float(v) for k, v in (fm.get("categories") or {}).items() if v is not None}
            total = fm.get("total")
            out[int(fm["year"])] = Budget(
                year=int(fm["year"]),
                path=p.relative_to(self.root),
                categories=cats,
                total=float(total) if total not in (None, "") else None,
                currency=str(fm.get("currency") or self.config.base_currency).upper(),
            )
        return out

    def find_asset(self, query: str) -> Asset:
        q = query.strip().lower()
        exact = [a for a in self.assets if q in (a.name.lower(), a.path.stem.lower())]
        if len(exact) == 1:
            return exact[0]
        fuzzy = [a for a in self.assets if q in a.name.lower() or q in a.path.stem.lower()]
        if len(fuzzy) == 1:
            return fuzzy[0]
        if not fuzzy:
            raise SystemExit(f"找不到资产: {query}")
        names = "、".join(a.name for a in fuzzy)
        raise SystemExit(f"匹配到多个资产，请写得更具体: {names}")

    def read(self, asset: Asset) -> str:
        return (self.root / asset.path).read_text(encoding="utf-8")

    def write(self, asset: Asset, text: str) -> None:
        (self.root / asset.path).write_text(text, encoding="utf-8")
        self._assets = None
