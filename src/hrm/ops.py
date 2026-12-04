"""写操作与序列化：CLI 与 Web 共用，保证两边行为一致。"""

from __future__ import annotations

import re
from datetime import date
from pathlib import Path
from typing import Any

from hrm import core
from hrm.dates import coerce_date, parse_cycle
from hrm.vault import (
    ASSET_DIR, STATUSES, TEMPLATE_DIR, Asset, Vault,
    append_payment_row, format_yaml_scalar, set_frontmatter_field, split_frontmatter,
)


class OpError(ValueError):
    """用户输入或数据导致的操作失败（CLI 打印，Web 返回 400）。"""


CORE_FIELDS = (
    "type", "name", "category", "status", "cost", "currency", "cycle", "start_date", "next_payment", "end_date",
    "pay_until", "cancel_date", "auto_renew", "remind_days", "budget_category", "payment_method", "owner", "provider",
)
_DATE_FIELDS = {"start_date", "next_payment", "end_date", "pay_until", "cancel_date"}
_KEY_RE = re.compile(r"[A-Za-z_]\w*")


def safe_filename(name: str) -> str:
    return re.sub(r'[\\/:*?"<>|#^\[\]]', "-", name).strip() or "未命名"


def normalize_field(key: str, value: Any) -> Any:
    """校验并规范化单个 frontmatter 字段，非法时抛 OpError。"""
    if not _KEY_RE.fullmatch(key) or key == "type":
        raise OpError(f"不允许修改字段: {key}")
    if value == "":
        value = None
    if value is None:
        if key in ("name", "cost", "cycle"):
            raise OpError(f"{key} 不能为空")
        return None
    try:
        if key in _DATE_FIELDS:
            return coerce_date(value)
        if key == "cycle":
            parse_cycle(value)
            return str(value).strip()
        if key == "cost":
            return float(value) if float(value) != int(float(value)) else int(float(value))
        if key == "remind_days":
            return int(value)
        if key == "auto_renew":
            return value if isinstance(value, bool) else str(value).lower() in ("true", "1", "yes", "是", "on")
        if key == "status":
            if value not in STATUSES:
                raise OpError(f"status 只能是 {', '.join(STATUSES)}")
            return value
        if key == "currency":
            return str(value).strip().upper()
    except (TypeError, ValueError) as exc:
        if isinstance(exc, OpError):
            raise
        raise OpError(f"{key}: {exc}") from None
    if isinstance(value, (str, int, float, bool, list)):
        return value.strip() if isinstance(value, str) else value
    raise OpError(f"{key}: 不支持的值类型")


# ---------------------------------------------------------------- writes


def update_fields(vault: Vault, asset: Asset, fields: dict[str, Any]) -> None:
    text = vault.read(asset)
    for key, value in fields.items():
        text = set_frontmatter_field(text, key, normalize_field(key, value))
    vault.write(asset, text)


def pay(
    vault: Vault, asset: Asset, today: date, *, paid_on: date | None = None,
    amount: float | None = None, note: str = "", extend: bool = True,
) -> str:
    paid_on = paid_on or today
    amount = asset.cost if amount is None else amount
    text = append_payment_row(vault.read(asset), paid_on, amount, note)
    if asset.cycle.once:
        text = set_frontmatter_field(text, "next_payment", None)
        msg = "一次性付费已记账，已清空 next_payment"
    else:
        base = asset.next_payment or core.next_due(asset, today) or paid_on
        new_next = asset.cycle.shift(base, 1)
        text = set_frontmatter_field(text, "next_payment", new_next)
        msg = f"下次付费日 {base} → {new_next}"
        if extend and not asset.auto_renew and asset.end_date and asset.end_date < new_next:
            new_end = asset.cycle.shift(asset.end_date, 1)
            text = set_frontmatter_field(text, "end_date", new_end)
            msg += f"；到期日 {asset.end_date} → {new_end}"
    vault.write(asset, text)
    return f"{asset.name} 记账 {amount:g} {asset.currency}（{paid_on}），{msg}"


def create(
    vault: Vault, kind: str, name: str, today: date, *,
    category: str | None = None, fields: dict[str, Any] | None = None,
) -> Path:
    name = (name or "").strip()
    if not name:
        raise OpError("名称不能为空")
    tpl_dir = vault.root / TEMPLATE_DIR
    tpl = tpl_dir / f"{kind}模板.md"
    if not tpl.exists():
        tpl = tpl_dir / "通用资产模板.md"
    if not tpl.exists():
        raise OpError(f"找不到模板：{tpl}")
    text = tpl.read_text(encoding="utf-8")
    text = text.replace("{{title}}", name).replace("{{date}}", today.isoformat())
    fm, _ = split_frontmatter(text)
    category = (category or (kind if tpl.stem == "通用资产模板" else fm.get("category")) or kind).strip()
    if not category or "/" in category or category.startswith("."):
        raise OpError(f"分类名称不合法: {category!r}")
    text = set_frontmatter_field(text, "category", category)
    for key, value in (fields or {}).items():
        text = set_frontmatter_field(text, key, normalize_field(key, value))
    dest = vault.root / ASSET_DIR / safe_filename(category) / f"{safe_filename(name)}.md"
    if dest.exists():
        raise OpError(f"已存在：{dest.relative_to(vault.root)}")
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(text, encoding="utf-8")
    vault._assets = None
    return dest.relative_to(vault.root)


def sync(vault: Vault, today: date, dry_run: bool = False) -> list[str]:
    changes = []
    for a in list(vault.assets):
        if a.status != "active":
            continue
        updates: dict[str, object] = {}
        if a.auto_renew and not a.cycle.once:
            if a.next_payment and a.next_payment < today:
                due = core.next_due(a, today)
                if due:
                    updates["next_payment"] = due
            if a.end_date and a.end_date < today:
                updates["end_date"] = core.expiry(a, today)
        elif a.end_date and a.end_date < today and not a.auto_renew:
            updates["status"] = "expired"
        if not updates:
            continue
        text = vault.read(a)
        for k, v in updates.items():
            changes.append(f"{a.name}: {k} {format_yaml_scalar(a.meta.get(k))} → {format_yaml_scalar(v)}")
            text = set_frontmatter_field(text, k, v)
        if not dry_run:
            vault.write(a, text)
    return changes


# ---------------------------------------------------------------- reads


def _iso(d: date | None) -> str | None:
    return d.isoformat() if d else None


def asset_dict(a: Asset, vault: Vault, today: date) -> dict[str, Any]:
    cfg = vault.config
    due, exp = core.next_due(a, today), core.expiry(a, today)
    return {
        "id": a.rel,
        "name": a.name, "category": a.category, "status": a.status,
        "cost": a.cost, "currency": a.currency, "cost_base": round(core.cost_base(a, cfg), 2),
        "cycle": str(a.meta.get("cycle") or ""), "cycle_label": a.cycle.label,
        "start_date": _iso(a.start_date), "next_payment": _iso(a.next_payment), "end_date": _iso(a.end_date),
        "pay_until": _iso(a.pay_until), "cancel_date": _iso(a.cancel_date),
        "auto_renew": a.auto_renew, "remind_days": a.remind_days,
        "budget_category": a.budget_category, "payment_method": a.payment_method,
        "owner": a.owner, "provider": a.provider,
        "next_due": _iso(due), "overdue": bool(due and due < today), "expiry": _iso(exp),
        "monthly_cost": round(core.monthly_cost(a, cfg, today), 2),
        "payments": [{"date": p.date.isoformat(), "amount": p.amount, "note": p.note} for p in a.payments],
        "issues": a.issues,
        "meta": {k: v for k, v in a.meta.items() if k not in CORE_FIELDS},
    }
