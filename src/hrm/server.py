"""本地 Web 面板：`hrm serve`。

- 每个请求都重新读取知识库 Markdown，Obsidian 中的修改立即可见；
- 页面上的修改通过 ops 模块写回同一批笔记，Obsidian 也立即可见；
- `/api/version` 返回文件指纹，前端轮询它实现自动刷新。

只监听本机；写操作要求 JSON 请求体并校验 Host / Origin，防止其他网页跨站改写笔记。
"""

from __future__ import annotations

import hashlib
import json
import mimetypes
import re
import traceback
import threading
import webbrowser
from datetime import date
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib import resources
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

from hrm import core, ops
from hrm.dates import coerce_date
from hrm.report import build_report
from hrm.vault import ASSET_DIR, BUDGET_DIR, CONFIG_NOTE, REPORT_DIR, STATUSES, TEMPLATE_DIR, Asset, Vault, split_frontmatter

WEB_DIR = resources.files("hrm") / "web"
_WATCHED = (ASSET_DIR, BUDGET_DIR, "系统")
_ASSET_TEMPLATE_RE = re.compile(r"\A---\s*\n(?:.*\n)*?type:\s*asset\s*\n", re.M)


# ---------------------------------------------------------------- data


def vault_version(root: Path) -> str:
    h = hashlib.sha1()
    for d in _WATCHED:
        base = root / d
        if not base.is_dir():
            continue
        for p in sorted(base.rglob("*.md")):
            st = p.stat()
            h.update(f"{p.relative_to(root)}|{st.st_mtime_ns}|{st.st_size}\n".encode())
    return h.hexdigest()[:16]


def _event_dict(e: core.Event, today: date) -> dict[str, Any]:
    a = e.asset
    return {
        "date": e.date.isoformat(), "days": e.days_from(today), "kind": e.kind,
        "id": a.rel, "name": a.name, "category": a.category,
        "amount": a.cost if e.kind == "payment" else 0, "currency": a.currency,
        "amount_base": round(e.amount, 2), "auto_renew": a.auto_renew,
        "payment_method": a.payment_method, "overdue": e.date < today,
    }


def state(vault: Vault, today: date, year: int | None = None) -> dict[str, Any]:
    cfg, assets = vault.config, vault.assets
    year = year or today.year
    budgets = vault.budgets()
    budget = budgets.get(year)
    events = core.upcoming_events(assets, cfg, today, cfg.report_horizon_days, cfg.expiry_horizon_days)
    rows = core.budget_rows(assets, cfg, year, today, budget)
    monthly = sum(core.monthly_cost(a, cfg, today) for a in assets)
    active = [a for a in assets if a.status == "active"]

    by_cat: dict[str, list[Asset]] = {}
    for a in active:
        by_cat.setdefault(a.category, []).append(a)

    flow = core.monthly_cashflow(assets, cfg, year, today)
    templates = sorted(p.stem.removesuffix("模板") for p in (vault.root / TEMPLATE_DIR).glob("*模板.md")
                       if _ASSET_TEMPLATE_RE.search(p.read_text(encoding="utf-8")))

    return {
        "today": today.isoformat(),
        "year": year,
        "version": vault_version(vault.root),
        "vault_name": vault.root.name,
        "base_currency": cfg.base_currency,
        "currencies": sorted({cfg.base_currency, *cfg.fx}),
        "statuses": list(STATUSES),
        "templates": templates,
        "horizon": {"payment": cfg.report_horizon_days, "expiry": cfg.expiry_horizon_days},
        "kpi": {
            "active": len(active),
            "monthly": round(monthly, 2),
            "yearly": round(monthly * 12, 2),
            "projected": round(sum(r.projected for r in rows), 2),
            "recorded": round(sum(r.recorded for r in rows), 2),
            "budget": budget.effective_total if budget else None,
            "overdue": sum(1 for e in events if e.kind == "payment" and e.date < today),
            "next30": round(sum(e.amount for e in events
                                if e.kind == "payment" and 0 <= e.days_from(today) <= 30), 2),
            "issues": sum(len(a.issues) for a in assets),
        },
        "assets": [ops.asset_dict(a, vault, today) for a in assets],
        "events": [_event_dict(e, today) for e in events],
        "budget": {
            "year": year,
            "note": budget.path.as_posix() if budget else None,
            "total": budget.effective_total if budget else None,
            "rows": [{
                "category": r.category, "budget": r.budget, "projected": round(r.projected, 2),
                "to_date": round(r.to_date, 2), "recorded": round(r.recorded, 2), "usage": r.usage,
            } for r in rows],
        },
        "budget_years": sorted(set(budgets) | {today.year}),
        "budget_categories": sorted({c for b in budgets.values() for c in b.categories}),
        "categories": sorted({a.category for a in assets}),
        "by_category": [{
            "category": c, "count": len(items),
            "monthly": round(sum(core.monthly_cost(a, cfg, today) for a in items), 2),
        } for c, items in sorted(by_cat.items(), key=lambda kv: -sum(core.monthly_cost(a, cfg, today) for a in kv[1]))],
        "cashflow": [{
            "month": m, "total": round(sum(x[2] for x in items), 2),
            "items": [{"date": d.isoformat(), "id": a.rel, "name": a.name, "category": a.category,
                       "amount_base": round(amt, 2)} for d, a, amt in items],
        } for m, items in flow.items()],
    }


def asset_detail(vault: Vault, asset: Asset, today: date) -> dict[str, Any]:
    _, body = split_frontmatter(vault.read(asset))
    return {**ops.asset_dict(asset, vault, today), "body": body}


def find_by_id(vault: Vault, asset_id: str) -> Asset:
    target = (vault.root / asset_id).resolve()
    base = (vault.root / ASSET_DIR).resolve()
    if base not in target.parents or target.suffix != ".md":
        raise ops.OpError("非法的资产路径")
    for a in vault.assets:
        if a.rel == asset_id:
            return a
    raise LookupError(f"找不到资产: {asset_id}")


# ---------------------------------------------------------------- http


class Handler(BaseHTTPRequestHandler):
    server: "HrmServer"
    protocol_version = "HTTP/1.1"

    def log_message(self, fmt: str, *args: Any) -> None:  # 安静一些：只打印写操作和错误
        if self.command != "GET" or (len(args) > 1 and str(args[1]).startswith(("4", "5"))):
            super().log_message(fmt, *args)

    # -- helpers

    def _vault(self) -> Vault:
        return Vault(self.server.vault_root)

    def _today(self) -> date:
        return self.server.fixed_today or date.today()

    def _send(self, status: int, body: bytes, ctype: str) -> None:
        self.send_response(status)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.end_headers()
        if self.command != "HEAD":
            self.wfile.write(body)

    def _json(self, data: Any, status: int = 200) -> None:
        self._send(status, json.dumps(data, ensure_ascii=False, default=str).encode(), "application/json; charset=utf-8")

    def _error(self, status: int, msg: str) -> None:
        self._json({"error": msg}, status)

    def _host_ok(self) -> bool:
        host = (self.headers.get("Host") or "").rsplit(":", 1)[0].strip("[]")
        allowed = {"localhost", "127.0.0.1", "::1", self.server.bind_host}
        if host not in allowed:
            return False
        origin = self.headers.get("Origin")
        if origin:
            o = urlsplit(origin).hostname or ""
            return o in allowed
        return True

    def _body(self) -> dict[str, Any]:
        if "application/json" not in (self.headers.get("Content-Type") or ""):
            raise ops.OpError("请求体必须是 JSON")
        length = int(self.headers.get("Content-Length") or 0)
        if length > 1_000_000:
            raise ops.OpError("请求体过大")
        data = json.loads(self.rfile.read(length) or b"{}")
        if not isinstance(data, dict):
            raise ops.OpError("请求体必须是 JSON 对象")
        return data

    # -- routing

    def do_HEAD(self) -> None:
        self.do_GET()

    def do_GET(self) -> None:
        self._guard(self._get)

    def do_POST(self) -> None:
        self._guard(self._post)

    def _guard(self, fn) -> None:
        try:
            fn()
        except Exception as exc:  # 未预期的错误也要回一个 JSON，而不是断开连接
            traceback.print_exc()
            self._error(HTTPStatus.INTERNAL_SERVER_ERROR, f"服务器错误：{exc}")

    def _get(self) -> None:
        if not self._host_ok():
            return self._error(HTTPStatus.FORBIDDEN, "Host 不被允许")
        url = urlsplit(self.path)
        q = {k: v[-1] for k, v in parse_qs(url.query).items()}
        try:
            if url.path == "/api/version":
                return self._json({"version": vault_version(self.server.vault_root)})
            if url.path == "/api/state":
                year = int(q["year"]) if q.get("year") else None
                return self._json(state(self._vault(), self._today(), year))
            if url.path == "/api/asset":
                v = self._vault()
                return self._json(asset_detail(v, find_by_id(v, q.get("id", "")), self._today()))
            return self._static(url.path)
        except LookupError as exc:
            return self._error(HTTPStatus.NOT_FOUND, str(exc))
        except (ops.OpError, ValueError) as exc:
            return self._error(HTTPStatus.BAD_REQUEST, str(exc))

    def _post(self) -> None:
        if not self._host_ok():
            return self._error(HTTPStatus.FORBIDDEN, "Host / Origin 不被允许")
        path = urlsplit(self.path).path
        today = self._today()
        with self.server.write_lock:
            try:
                data = self._body()
                v = self._vault()
                if path == "/api/asset/update":
                    a = find_by_id(v, str(data.get("id", "")))
                    fields = data.get("fields") or {}
                    if not isinstance(fields, dict) or not fields:
                        raise ops.OpError("没有要修改的字段")
                    ops.update_fields(v, a, fields)
                    return self._json({"ok": True, "message": f"已保存 {a.name}", "id": a.rel})
                if path == "/api/asset/pay":
                    a = find_by_id(v, str(data.get("id", "")))
                    amount = data.get("amount")
                    msg = ops.pay(
                        v, a, today,
                        paid_on=coerce_date(data.get("date")) if data.get("date") else None,
                        amount=float(amount) if amount not in (None, "") else None,
                        note=str(data.get("note") or "").replace("|", "／").replace("\n", " "),
                        extend=bool(data.get("extend", True)),
                    )
                    return self._json({"ok": True, "message": msg, "id": a.rel})
                if path == "/api/asset/create":
                    fields = data.get("fields") or {}
                    if not isinstance(fields, dict):
                        raise ops.OpError("fields 必须是对象")
                    rel = ops.create(v, str(data.get("kind") or "通用资产"), str(data.get("name") or ""), today,
                                     category=data.get("category") or None, fields=fields)
                    return self._json({"ok": True, "message": f"已创建 {rel}", "id": rel.as_posix()})
                if path == "/api/sync":
                    changes = ops.sync(v, today, dry_run=bool(data.get("dry_run")))
                    return self._json({"ok": True, "changes": changes,
                                       "message": f"已更新 {len(changes)} 处" if changes else "所有资产已是最新"})
                if path == "/api/report":
                    out = v.root / REPORT_DIR / "资产报告.md"
                    out.parent.mkdir(parents=True, exist_ok=True)
                    out.write_text(build_report(v, today), encoding="utf-8")
                    return self._json({"ok": True, "message": f"已生成 {out.relative_to(v.root)}"})
                return self._error(HTTPStatus.NOT_FOUND, "未知接口")
            except LookupError as exc:
                return self._error(HTTPStatus.NOT_FOUND, str(exc))
            except (ops.OpError, ValueError, json.JSONDecodeError) as exc:
                return self._error(HTTPStatus.BAD_REQUEST, str(exc))

    def _static(self, path: str) -> None:
        name = "index.html" if path in ("/", "/index.html") else path.removeprefix("/static/")
        if "/" in name or name.startswith(".") or not name:
            return self._error(HTTPStatus.NOT_FOUND, "Not found")
        res = WEB_DIR / name
        if not res.is_file():
            return self._error(HTTPStatus.NOT_FOUND, "Not found")
        ctype = mimetypes.guess_type(name)[0] or "application/octet-stream"
        if ctype.startswith("text/") or ctype.endswith("javascript"):
            ctype += "; charset=utf-8"
        self._send(200, res.read_bytes(), ctype)


class HrmServer(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, vault_root: Path, host: str, port: int, today: date | None):
        super().__init__((host, port), Handler)
        self.vault_root = vault_root
        self.bind_host = host
        self.fixed_today = today
        self.write_lock = threading.Lock()


def serve(vault_root: Path, host: str = "127.0.0.1", port: int = 8787,
          today: date | None = None, open_browser: bool = False) -> None:
    if not (vault_root / CONFIG_NOTE).exists() and not (vault_root / ASSET_DIR).is_dir():
        raise SystemExit(f"不是有效的知识库: {vault_root}")
    httpd = HrmServer(vault_root, host, port, today)
    url = f"http://{'localhost' if host in ('127.0.0.1', '0.0.0.0') else host}:{httpd.server_port}/"
    print(f"家庭资产面板：{url}\n知识库：{vault_root}\n按 Ctrl+C 退出")
    if open_browser:
        threading.Timer(0.5, webbrowser.open, args=(url,)).start()
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        print("\n已停止")
    finally:
        httpd.server_close()
