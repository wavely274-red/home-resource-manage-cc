// 家庭资产 Web 面板：所有数据来自 /api（即 Obsidian 知识库中的 Markdown），修改写回同一批笔记。

const $ = (sel, el = document) => el.querySelector(sel);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
const SYM = { CNY: "¥", USD: "$", HKD: "HK$", EUR: "€", JPY: "JP¥", GBP: "£" };
const money = (v, cur = S?.base_currency || "CNY") =>
  (SYM[cur] ?? `${cur} `) + Number(v || 0).toLocaleString("zh-CN", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const moneyShort = (v, cur) => (SYM[cur] ?? `${cur} `) + Number(v || 0).toLocaleString("zh-CN", { maximumFractionDigits: 0 });
const relDays = (d) => (d === 0 ? "今天" : d === 1 ? "明天" : d < 0 ? `逾期 ${-d} 天` : `${d} 天后`);
const WEEK = "日一二三四五六";
const weekday = (iso) => `周${WEEK[new Date(`${iso}T00:00:00`).getDay()]}`;
const mmdd = (iso) => iso.slice(5).replace("-", "/");

const META_LABELS = {
  insured: "被保险人", beneficiary: "受益人", policy_no: "保单号", insurance_type: "险种", sum_insured: "保额",
  agent_contact: "代理人", claim_phone: "理赔电话", serial_no: "序列号", account: "账号",
};
const STATUS = { active: "生效中", paused: "暂停", cancelled: "已取消", expired: "已过期" };
const CYCLES = [
  ["monthly", "每月"], ["quarterly", "每季度"], ["semiannual", "每半年"], ["yearly", "每年"],
  ["weekly", "每周"], ["biweekly", "每两周"], ["bimonthly", "每两月"], ["biennial", "每两年"], ["once", "一次性"],
];

let S = null; // 最近一次 /api/state
let year = null; // 预算/日历查看的年份
let openId = null; // 抽屉里打开的资产
const filters = { q: "", category: "", status: "active" };

// ------------------------------------------------------------------ api

async function api(path, body) {
  const opt = body
    ? { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) }
    : {};
  const res = await fetch(path, opt);
  const data = await res.json().catch(() => ({ error: res.statusText }));
  if (!res.ok) throw new Error(data.error || res.statusText);
  return data;
}

async function load() {
  S = await api(`/api/state${year ? `?year=${year}` : ""}`);
  year = S.year;
  fillDatalists();
  render();
  if (openId) await openDrawer(openId, { quiet: true });
  $("#sync-state").textContent = `已同步 ${new Date().toLocaleTimeString("zh-CN", { hour12: false })}`;
}

function toast(msg, error = false) {
  const t = $("#toast");
  t.textContent = msg;
  t.className = `toast show${error ? " error" : ""}`;
  clearTimeout(toast.timer);
  toast.timer = setTimeout(() => (t.className = "toast"), error ? 5000 : 2600);
}

function obsidianUrl(path) {
  const file = path.replace(/\.md$/, "");
  return `obsidian://open?vault=${encodeURIComponent(S.vault_name)}&file=${encodeURIComponent(file)}`;
}

function fillDatalists() {
  const opts = (arr) => arr.map((v) => `<option value="${esc(v)}">`).join("");
  $("#dl-categories").innerHTML = opts(S.categories);
  $("#dl-currencies").innerHTML = opts(S.currencies);
  $("#dl-budgetcats").innerHTML = opts(S.budget_categories);
}

const assetById = (id) => S.assets.find((a) => a.id === id);

// ------------------------------------------------------------------ routing

const ROUTES = { overview: renderOverview, assets: renderAssets, calendar: renderCalendar, budget: renderBudget };
const route = () => (location.hash.replace(/^#\//, "").split("?")[0] || "overview");

function render() {
  if (!S) return;
  const r = ROUTES[route()] ? route() : "overview";
  document.querySelectorAll("#tabs a").forEach((a) => a.classList.toggle("active", a.dataset.route === r));
  $("#view").innerHTML = ROUTES[r]();
}

// ------------------------------------------------------------------ views

function progress(done, projected, total) {
  if (!total) return "";
  const over = projected > total;
  const w = (v) => `${Math.min(100, (v / total) * 100).toFixed(1)}%`;
  return `<div class="progress${over ? " over" : ""}"><span class="p-proj" style="width:${w(projected)}"></span><span class="p-done" style="width:${w(done)}"></span></div>`;
}

function eventItem(e) {
  const isPay = e.kind === "payment";
  const badge = isPay
    ? `<span class="chip ${e.auto_renew ? "" : "warn"}">${e.auto_renew ? "自动扣费" : "需手动付"}</span>`
    : `<span class="chip ${e.auto_renew ? "accent" : "danger"}">${e.auto_renew ? "到期·会续期" : "到期·需处理"}</span>`;
  return `<li class="event${e.overdue ? " overdue" : ""}" data-open="${esc(e.id)}">
    <div class="date"><b class="num">${mmdd(e.date)}</b><span>${weekday(e.date)}</span></div>
    <div style="min-width:0">
      <div class="title">${esc(e.name)}</div>
      <div class="meta"><span class="rel">${relDays(e.days)}</span> · ${esc(e.category)} ${badge}</div>
    </div>
    <div class="amt num">${isPay ? money(e.amount, e.currency) : "—"}${isPay && e.currency !== S.base_currency ? `<span class="small muted">≈ ${money(e.amount_base)}</span>` : ""}</div>
  </li>`;
}

function renderOverview() {
  const k = S.kpi;
  const pays = S.events.filter((e) => e.kind === "payment");
  const exps = S.events.filter((e) => e.kind === "expiry");
  const maxCat = Math.max(1, ...S.by_category.map((c) => c.monthly));
  const usage = k.budget ? k.projected / k.budget : null;
  return `
  <div class="page-head">
    <div><h1>总览</h1><div class="sub">基准日 ${S.today} · 数据来自知识库「${esc(S.vault_name)}」</div></div>
  </div>
  <div class="grid kpis">
    <div class="card kpi"><div class="label">月均固定支出</div><div class="value num">${money(k.monthly)}</div><div class="hint">${k.active} 项生效中</div></div>
    <div class="card kpi"><div class="label">年化固定支出</div><div class="value num">${money(k.yearly)}</div><div class="hint">按周期折算</div></div>
    <div class="card kpi ${usage > 1 ? "alert" : ""}"><div class="label">${S.year} 年预计 / 预算</div>
      <div class="value num">${moneyShort(k.projected, S.base_currency)}</div>
      <div class="hint">${k.budget ? `预算 ${moneyShort(k.budget, S.base_currency)} · ${(usage * 100).toFixed(0)}%` : "未设置预算"}</div></div>
    <div class="card kpi"><div class="label">30 天内应付</div><div class="value num">${money(k.next30)}</div><div class="hint">含自动扣费</div></div>
    <div class="card kpi ${k.overdue ? "alert" : ""}"><div class="label">逾期未付</div><div class="value num">${k.overdue} 项</div><div class="hint">${k.overdue ? "付款后点「记一笔付款」" : "一切正常"}</div></div>
    ${k.issues ? `<div class="card kpi warn"><div class="label">数据问题</div><div class="value num">${k.issues} 条</div><div class="hint">在资产详情中查看</div></div>` : ""}
  </div>
  <div class="grid two">
    <div class="card">
      <h2>接下来要付 <span class="muted">未来 ${S.horizon.payment} 天</span></h2>
      ${pays.length ? `<ul class="events">${pays.map(eventItem).join("")}</ul>` : `<div class="empty">暂无</div>`}
    </div>
    <div>
      <div class="card">
        <h2>即将到期 <span class="muted">${S.horizon.expiry} 天内 / 各自提醒期内</span></h2>
        ${exps.length ? `<ul class="events">${exps.map(eventItem).join("")}</ul>` : `<div class="empty">暂无</div>`}
      </div>
      <div class="card">
        <h2>按分类 <span class="muted">月均</span></h2>
        <div class="bars">${S.by_category.map((c) => `
          <div class="bar-row">
            <div class="top"><span>${esc(c.category)} <span class="muted">${c.count} 项</span></span><span class="num">${money(c.monthly)}</span></div>
            <div class="progress"><span class="p-done" style="width:${((c.monthly / maxCat) * 100).toFixed(1)}%"></span></div>
          </div>`).join("")}</div>
      </div>
      <div class="card">
        <h2>${S.year} 预算执行 <a href="#/budget" class="small">详情 →</a></h2>
        <div class="bars">${S.budget.rows.map((r) => `
          <div class="bar-row">
            <div class="top"><span>${esc(r.category)}</span><span class="num muted">${moneyShort(r.projected, S.base_currency)} / ${r.budget ? moneyShort(r.budget, S.base_currency) : "—"}</span></div>
            ${r.budget ? progress(r.to_date, r.projected, r.budget) : ""}
          </div>`).join("")}</div>
      </div>
    </div>
  </div>`;
}

function renderAssets() {
  const q = filters.q.trim().toLowerCase();
  const list = S.assets
    .filter((a) => (filters.status === "all" ? true : a.status === filters.status))
    .filter((a) => !filters.category || a.category === filters.category)
    .filter((a) => !q || [a.name, a.category, a.provider, a.payment_method, a.owner].join(" ").toLowerCase().includes(q))
    .sort((a, b) => (a.next_due || "9999").localeCompare(b.next_due || "9999") || a.name.localeCompare(b.name, "zh"));
  const total = list.reduce((s, a) => s + a.monthly_cost, 0);
  const statusOpts = [["active", "生效中"], ["all", "全部"], ["paused", "暂停"], ["cancelled", "已取消"], ["expired", "已过期"]];
  return `
  <div class="page-head"><div><h1>资产</h1><div class="sub">点击一行查看详情、记账或编辑</div></div></div>
  <div class="card">
    <div class="toolbar">
      <input type="search" id="f-q" placeholder="搜索名称、服务商、付款方式…" value="${esc(filters.q)}">
      <select id="f-cat"><option value="">全部分类</option>${S.categories.map((c) => `<option ${c === filters.category ? "selected" : ""}>${esc(c)}</option>`).join("")}</select>
      <select id="f-status">${statusOpts.map(([v, l]) => `<option value="${v}" ${v === filters.status ? "selected" : ""}>${l}</option>`).join("")}</select>
    </div>
    <div class="table-wrap">
    <table class="data">
      <thead><tr><th>名称</th><th>分类</th><th class="num">费用</th><th>周期</th><th>下次付费</th><th>到期</th><th class="num">月均</th><th>续费</th><th>状态</th></tr></thead>
      <tbody>${list.map((a) => `
        <tr data-open="${esc(a.id)}" class="${a.status === "active" ? "" : "inactive"}">
          <td><b>${esc(a.name)}</b>${a.issues.length ? ` <span class="chip warn" title="${esc(a.issues.join("\n"))}">!</span>` : ""}</td>
          <td>${esc(a.category)}</td>
          <td class="num">${money(a.cost, a.currency)}</td>
          <td>${esc(a.cycle_label)}</td>
          <td class="num">${a.next_due ? `${a.next_due}${a.overdue ? ' <span class="chip danger">逾期</span>' : ""}` : '<span class="muted">—</span>'}</td>
          <td class="num">${a.expiry || '<span class="muted">—</span>'}</td>
          <td class="num">${money(a.monthly_cost)}</td>
          <td>${a.auto_renew ? '<span class="chip accent">自动</span>' : ""}</td>
          <td>${STATUS[a.status]}</td>
        </tr>`).join("")}</tbody>
      <tfoot><tr><td colspan="6">共 ${list.length} 项</td><td class="num">${money(total)}</td><td colspan="2" class="muted small">年化 ${money(total * 12)}</td></tr></tfoot>
    </table>
    </div>
  </div>`;
}

function yearPicker() {
  const years = [...new Set([...S.budget_years, S.year, S.year - 1, S.year + 1])].sort();
  return `<select id="year-pick">${years.map((y) => `<option ${y === S.year ? "selected" : ""}>${y}</option>`).join("")}</select>`;
}

function renderCalendar() {
  const max = Math.max(1, ...S.cashflow.map((m) => m.total));
  const total = S.cashflow.reduce((s, m) => s + m.total, 0);
  const [ty, tm] = S.today.split("-").map(Number);
  return `
  <div class="page-head">
    <div><h1>付费日历</h1><div class="sub">${S.year} 年按周期推算的每一笔付费，合计 ${money(total)}</div></div>
    <div class="toolbar" style="margin:0">${yearPicker()}</div>
  </div>
  <div class="months">${S.cashflow.map((m) => `
    <div class="card month ${S.year === ty && m.month === tm ? "current" : ""}">
      <h3>${m.month} 月 <span class="num">${money(m.total)}</span></h3>
      <div class="heat" style="width:${((m.total / max) * 100).toFixed(1)}%"></div>
      <ul>${m.items.map((it) => `
        <li data-open="${esc(it.id)}" class="${it.date < S.today ? "past" : ""}">
          <span class="n"><span class="d num">${Number(it.date.slice(8))}日</span>${esc(it.name)}</span>
          <span class="num">${money(it.amount_base)}</span>
        </li>`).join("") || '<li class="muted">无</li>'}</ul>
    </div>`).join("")}
  </div>`;
}

function renderBudget() {
  const b = S.budget;
  const sum = (f) => b.rows.reduce((s, r) => s + (r[f] || 0), 0);
  const total = b.total ?? sum("budget");
  return `
  <div class="page-head">
    <div><h1>${b.year} 年预算</h1><div class="sub">${b.note
      ? `预算来自 <a href="${obsidianUrl(b.note)}">${esc(b.note)}</a>（在 Obsidian 中修改金额）`
      : `尚未设置：在知识库 预算/ 下新建 type: budget、year: ${b.year} 的笔记`}</div></div>
    <div class="toolbar" style="margin:0">${yearPicker()}</div>
  </div>
  <div class="grid kpis">
    <div class="card kpi"><div class="label">年度预算</div><div class="value num">${total ? money(total) : "—"}</div></div>
    <div class="card kpi ${total && sum("projected") > total ? "alert" : ""}"><div class="label">全年预计</div><div class="value num">${money(sum("projected"))}</div><div class="hint">${total ? `${((sum("projected") / total) * 100).toFixed(0)}%` : ""}</div></div>
    <div class="card kpi"><div class="label">截至今日应付</div><div class="value num">${money(sum("to_date"))}</div></div>
    <div class="card kpi"><div class="label">已记账</div><div class="value num">${money(sum("recorded"))}</div><div class="hint">来自各笔记「付款记录」</div></div>
  </div>
  <div class="card">
    <div class="table-wrap">
    <table class="data">
      <thead><tr><th>预算分类</th><th class="num">预算</th><th class="num">全年预计</th><th class="num">截至今日</th><th class="num">已记账</th><th style="width:30%">使用率</th></tr></thead>
      <tbody>${b.rows.map((r) => `
        <tr style="cursor:default">
          <td><b>${esc(r.category)}</b>${r.budget ? "" : ' <span class="chip warn">未列入预算</span>'}</td>
          <td class="num">${r.budget ? money(r.budget) : "—"}</td>
          <td class="num">${money(r.projected)}</td>
          <td class="num">${money(r.to_date)}</td>
          <td class="num">${money(r.recorded)}</td>
          <td><div style="display:flex;gap:8px;align-items:center">
            <div style="flex:1">${progress(r.to_date, r.projected, r.budget)}</div>
            <span class="num small ${r.usage > 1 ? "" : "muted"}" style="${r.usage > 1 ? "color:var(--danger)" : ""}">${r.usage == null ? "—" : `${(r.usage * 100).toFixed(0)}%`}</span>
          </div></td>
        </tr>`).join("")}</tbody>
    </table>
    </div>
    <p class="small muted" style="margin:12px 0 0">深色条 = 截至今日应付，浅色条 = 全年预计；超出预算显示为红色。</p>
  </div>`;
}

// ------------------------------------------------------------------ drawer

function mdToHtml(src) {
  // 极简 Markdown：标题、列表、表格、引用/callout、粗体、行内代码、wikilink
  const inline = (s) => esc(s)
    .replace(/!\[\[([^\]]+)\]\]/g, "📎 $1")
    .replace(/\[\[([^\]|]+)\|([^\]]+)\]\]/g, "$2")
    .replace(/\[\[([^\]]+)\]\]/g, "$1")
    .replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>")
    .replace(/`([^`]+)`/g, "<code>$1</code>");
  const lines = src.split("\n");
  const out = [];
  let skip = false;
  let i = 0;
  while (i < lines.length) {
    const ln = lines[i];
    if (/^#{1,2}\s/.test(ln)) skip = /^##\s*付款记录\s*$/.test(ln); // 付款记录单独展示
    if (skip || /^#\s/.test(ln)) { i++; continue; } // 一级标题即资产名，抽屉已显示
    if (/^\s*\|/.test(ln)) {
      const rows = [];
      while (i < lines.length && /^\s*\|/.test(lines[i])) rows.push(lines[i++]);
      const cells = (r) => r.replace(/\\\|/g, "\u0000").trim().replace(/^\||\|$/g, "").split("|").map((c) => inline(c.trim().replace(/\u0000/g, "|")));
      const body = rows.filter((r) => !/^\s*\|?\s*:?-{3,}/.test(r));
      const [head, ...rest] = body;
      out.push(`<table><thead><tr>${cells(head).map((c) => `<th>${c}</th>`).join("")}</tr></thead><tbody>${rest.map((r) => `<tr>${cells(r).map((c) => `<td>${c}</td>`).join("")}</tr>`).join("")}</tbody></table>`);
      continue;
    }
    if (/^\s*[-*]\s+/.test(ln) || /^\s*\d+\.\s+/.test(ln)) {
      const ordered = /^\s*\d+\./.test(ln);
      const items = [];
      while (i < lines.length && (/^\s*[-*]\s+/.test(lines[i]) || /^\s*\d+\.\s+/.test(lines[i]))) {
        items.push(lines[i++].replace(/^\s*([-*]|\d+\.)\s+/, ""));
      }
      const tag = ordered ? "ol" : "ul";
      out.push(`<${tag}>${items.filter((t) => t.trim()).map((t) => `<li>${inline(t)}</li>`).join("")}</${tag}>`);
      continue;
    }
    if (/^>\s?/.test(ln)) {
      const quote = [];
      while (i < lines.length && /^>\s?/.test(lines[i])) quote.push(lines[i++].replace(/^>\s?/, "").replace(/^\[!\w+\]\s*/, ""));
      out.push(`<blockquote>${quote.map(inline).join("<br>")}</blockquote>`);
      continue;
    }
    const h = ln.match(/^(#{2,4})\s+(.*)/);
    if (h) out.push(`<h${h[1].length}>${inline(h[2])}</h${h[1].length}>`);
    else if (ln.trim()) out.push(`<p>${inline(ln)}</p>`);
    i++;
  }
  return out.join("");
}

async function openDrawer(id, { quiet = false } = {}) {
  let a;
  try {
    a = await api(`/api/asset?id=${encodeURIComponent(id)}`);
  } catch (err) {
    if (!quiet) toast(err.message, true);
    closeDrawer();
    return;
  }
  openId = id;
  const row = (k, v) => (v === null || v === undefined || v === "" ? "" : `<dt>${k}</dt><dd>${v}</dd>`);
  const meta = Object.entries(a.meta).filter(([k]) => !["created", "tags"].includes(k));
  const fmtMeta = (v) => esc(Array.isArray(v) ? v.join("、") : typeof v === "object" && v ? JSON.stringify(v) : v);
  const payments = [...a.payments].reverse();
  $("#drawer").innerHTML = `
    <header>
      <div>
        <h2>${esc(a.name)}</h2>
        <div style="margin-top:6px;display:flex;gap:6px;flex-wrap:wrap">
          <span class="chip">${esc(a.category)}</span>
          <span class="chip ${a.status === "active" ? "accent" : ""}">${STATUS[a.status]}</span>
          ${a.auto_renew ? '<span class="chip accent">自动续费</span>' : ""}
          ${a.overdue ? '<span class="chip danger">逾期未付</span>' : ""}
        </div>
      </div>
      <button class="close" data-action="close" aria-label="关闭">×</button>
    </header>
    <div class="actions">
      ${a.status === "active" && a.cost > 0 ? `<button class="btn primary" data-action="pay">记一笔付款</button>` : ""}
      <button class="btn" data-action="edit">编辑</button>
      <a class="btn" href="${obsidianUrl(a.id)}">在 Obsidian 中打开</a>
    </div>
    ${a.issues.map((m) => `<div class="issue">⚠ ${esc(m)}</div>`).join("")}
    <dl class="kv">
      ${row("费用", `<span class="num">${money(a.cost, a.currency)}</span> / ${esc(a.cycle_label)}${a.currency !== S.base_currency ? ` <span class="muted">≈ ${money(a.cost_base)}</span>` : ""}`)}
      ${row("月均成本", a.monthly_cost ? `<span class="num">${money(a.monthly_cost)}</span>` : "")}
      ${row("下次付费", a.next_due ? `${a.next_due}${a.overdue ? ' <span class="chip danger">逾期</span>' : ""}` : "")}
      ${row("到期日", a.expiry)}
      ${row("开始日期", a.start_date)}
      ${row("缴费截止", a.pay_until)}
      ${row("取消日期", a.cancel_date)}
      ${row("付款方式", esc(a.payment_method))}
      ${row("提前提醒", `${a.remind_days} 天`)}
      ${row("预算分类", esc(a.budget_category))}
      ${row("服务商", esc(a.provider))}
      ${row("归属", esc(a.owner))}
      ${meta.map(([k, v]) => row(esc(META_LABELS[k] ?? k), fmtMeta(v))).join("")}
    </dl>
    <h3>付款记录（${payments.length}）</h3>
    ${payments.length ? `<table class="data" style="font-size:13px"><thead><tr><th>日期</th><th class="num">金额</th><th>备注</th></tr></thead><tbody>${payments.map((p) => `<tr style="cursor:default"><td style="font-variant-numeric:tabular-nums">${p.date}</td><td class="num">${money(p.amount, a.currency)}</td><td>${esc(p.note)}</td></tr>`).join("")}</tbody></table>` : '<div class="muted small">暂无记录</div>'}
    <h3>笔记内容 <span class="small">· <a href="${obsidianUrl(a.id)}">在 Obsidian 中编辑</a></span></h3>
    <div class="note-body">${mdToHtml(a.body) || '<span class="muted small">（空）</span>'}</div>
    <p class="small muted" style="margin-top:24px">${esc(a.id)}</p>`;
  $("#drawer").hidden = false;
  $("#scrim").hidden = false;
  $("#drawer").dataset.id = id;
  $("#drawer")._asset = a;
}

function closeDrawer() {
  openId = null;
  $("#drawer").hidden = true;
  $("#scrim").hidden = true;
}

// ------------------------------------------------------------------ modals

const FIELDS = [
  ["name", "名称", "text"],
  ["category", "分类", "list:dl-categories"],
  ["status", "状态", "status"],
  ["cost", "每期金额", "number"],
  ["currency", "币种", "list:dl-currencies"],
  ["cycle", "付费周期", "cycle"],
  ["auto_renew", "自动续费 / 自动扣款", "bool"],
  ["start_date", "开始日期", "date", "首次付费或生效日，用于统计当年成本"],
  ["next_payment", "下次付费日", "date"],
  ["end_date", "到期日", "date", "合同 / 保单 / 证件到期"],
  ["pay_until", "缴费截止", "date", "如保险 20 年缴，之后不再付费"],
  ["cancel_date", "取消日期", "date"],
  ["remind_days", "提前提醒（天）", "number"],
  ["budget_category", "预算分类", "list:dl-budgetcats"],
  ["payment_method", "付款方式", "text"],
  ["provider", "服务商", "text"],
  ["owner", "归属", "text"],
];

function fieldHtml([key, label, type, help], value, { isNew = false } = {}) {
  const v = value ?? "";
  let input;
  if (type === "status") {
    input = `<select name="${key}">${Object.entries(STATUS).map(([k, l]) => `<option value="${k}" ${k === v ? "selected" : ""}>${l}</option>`).join("")}</select>`;
  } else if (type === "cycle") {
    const known = CYCLES.some(([k]) => k === v);
    input = `<select name="${key}">${isNew ? '<option value="">按模板默认</option>' : ""}${CYCLES.map(([k, l]) => `<option value="${k}" ${k === v ? "selected" : ""}>${l}</option>`).join("")}${v && !known ? `<option value="${esc(v)}" selected>${esc(v)}</option>` : ""}</select>`;
  } else if (type === "bool") {
    const cur = v === "" ? "" : String(v);
    input = `<select name="${key}">${isNew ? '<option value="">按模板默认</option>' : ""}<option value="true" ${cur === "true" ? "selected" : ""}>是</option><option value="false" ${cur === "false" ? "selected" : ""}>否</option></select>`;
  } else if (type.startsWith("list:")) {
    input = `<input name="${key}" list="${type.slice(5)}" value="${esc(v)}" autocomplete="off">`;
  } else {
    input = `<input name="${key}" type="${type}" value="${esc(v)}" ${type === "number" ? 'step="any"' : ""} ${key === "name" ? "required" : ""}>`;
  }
  input = input.replace(/^<(select|input) /, `<$1 id="fld-${key}" `);
  return `<div class="field"><label for="fld-${key}">${label}</label>${input}${help ? `<span class="help">${help}</span>` : ""}</div>`;
}

function showModal(html, onSubmit) {
  const m = $("#modal");
  m.innerHTML = `<form method="dialog" novalidate>${html}</form>`;
  const form = $("form", m);
  form.addEventListener("submit", async (ev) => {
    ev.preventDefault();
    if (ev.submitter?.value === "cancel") return m.close();
    const btn = $('button[type=submit]:not([value="cancel"])', form);
    btn.disabled = true;
    $(".form-error", form).textContent = "";
    try {
      const msg = await onSubmit(new FormData(form), form);
      m.close();
      if (msg) toast(msg);
    } catch (err) {
      $(".form-error", form).textContent = err.message;
    } finally {
      btn.disabled = false;
    }
  });
  m.showModal();
  $("input:not([type=hidden]), select", form)?.focus();
}

const modalShell = (title, body, okText) => `
  <div class="m-head"><h2>${title}</h2><button class="close" type="submit" value="cancel" formnovalidate aria-label="关闭">×</button></div>
  <div class="m-body">${body}</div>
  <div class="m-foot"><span class="form-error"></span><button class="btn" type="submit" value="cancel" formnovalidate>取消</button><button class="btn primary" type="submit">${okText}</button></div>`;

function openPay(a) {
  const extendable = !a.auto_renew && a.end_date;
  showModal(modalShell(`记一笔付款 · ${esc(a.name)}`, `
    <div class="form-grid">
      <div class="field"><label for="pay-date">付款日期</label><input id="pay-date" type="date" name="date" value="${S.today}" required></div>
      <div class="field"><label for="pay-amount">金额（${esc(a.currency)}）</label><input id="pay-amount" type="number" step="any" name="amount" value="${a.cost}"></div>
      <div class="field wide"><label for="pay-note">备注</label><input id="pay-note" name="note" placeholder="如：续保、活动价…"></div>
      ${extendable ? `<label class="check field wide"><input type="checkbox" name="extend" checked> 视为续约：到期日 ${a.end_date} 顺延一个周期</label>` : ""}
    </div>
    <p class="small muted">将在笔记「付款记录」追加一行，并把下次付费日 ${a.cycle_label === "一次性" ? "清空" : `从 ${a.next_payment || a.next_due || "—"} 推进一个周期`}。</p>
  `, "记账"), async (fd) => {
    const r = await api("/api/asset/pay", {
      id: a.id, date: fd.get("date"), amount: fd.get("amount"), note: fd.get("note"), extend: extendable ? fd.get("extend") === "on" : true,
    });
    await load();
    return r.message;
  });
}

function openEdit(a) {
  const val = (k) => (k === "next_payment" ? a.next_payment : a[k]);
  showModal(modalShell(`编辑 · ${esc(a.name)}`, `
    <div class="form-grid">${FIELDS.map((f) => fieldHtml(f, val(f[0]))).join("")}</div>
    <p class="small muted">只会改写笔记 frontmatter 中变动的字段，正文和注释保持不变。</p>
  `, "保存"), async (fd) => {
    const fields = {};
    for (const [key] of FIELDS) {
      const now = fd.get(key) ?? "";
      const before = val(key) ?? "";
      if (String(now) !== String(before)) fields[key] = now === "" ? null : now;
    }
    if (!Object.keys(fields).length) return "没有修改";
    const r = await api("/api/asset/update", { id: a.id, fields });
    await load();
    return r.message;
  });
}

function openNew() {
  const kinds = S.templates.length ? S.templates : ["通用资产"];
  const skip = new Set(["status", "cancel_date"]);
  showModal(modalShell("新增资产", `
    <div class="form-grid">
      <div class="field"><label for="fld-kind">模板</label><select id="fld-kind" name="kind">${kinds.map((k) => `<option ${k === "订阅" ? "selected" : ""}>${esc(k)}</option>`).join("")}</select>
        <span class="help">选择「通用资产」时请填写分类（如 公共事业、证件、保修）</span></div>
      ${FIELDS.filter(([k]) => !skip.has(k)).map((f) => fieldHtml(f, f[0] === "currency" ? S.base_currency : "", { isNew: true })).join("")}
    </div>
    <p class="small muted">会在知识库 资产/&lt;分类&gt;/ 下按模板创建一篇笔记，留空的字段保持模板默认值。</p>
  `, "创建"), async (fd) => {
    const fields = {};
    for (const [key] of FIELDS) {
      if (skip.has(key) || key === "name" || key === "category") continue;
      const v = fd.get(key);
      if (v !== null && v !== "") fields[key] = v;
    }
    if (!fd.get("name")) throw new Error("请填写名称");
    const r = await api("/api/asset/create", {
      kind: fd.get("kind"), name: fd.get("name"), category: fd.get("category") || null, fields,
    });
    await load();
    await openDrawer(r.id);
    return r.message;
  });
}

// ------------------------------------------------------------------ events

document.addEventListener("click", (ev) => {
  const opener = ev.target.closest("[data-open]");
  if (opener && !ev.target.closest("a")) return void openDrawer(opener.dataset.open);
  const act = ev.target.closest("[data-action]")?.dataset.action;
  const a = $("#drawer")._asset;
  if (act === "close") closeDrawer();
  if (act === "pay" && a) openPay(a);
  if (act === "edit" && a) openEdit(a);
});
$("#scrim").addEventListener("click", closeDrawer);
document.addEventListener("keydown", (ev) => {
  if (ev.key === "Escape" && !$("#modal").open) closeDrawer();
});

document.addEventListener("input", (ev) => {
  if (ev.target.id === "f-q") {
    filters.q = ev.target.value;
    const pos = ev.target.selectionStart;
    render();
    const el = $("#f-q");
    el.focus();
    el.setSelectionRange(pos, pos);
  }
});
document.addEventListener("change", async (ev) => {
  if (ev.target.id === "f-cat") { filters.category = ev.target.value; render(); }
  if (ev.target.id === "f-status") { filters.status = ev.target.value; render(); }
  if (ev.target.id === "year-pick") { year = Number(ev.target.value); await load(); }
});

$("#btn-new").addEventListener("click", () => S && openNew());
$("#btn-sync").addEventListener("click", async (ev) => {
  const btn = ev.currentTarget;
  btn.disabled = true;
  try {
    const r = await api("/api/sync", {});
    await api("/api/report", {});
    await load();
    toast(r.changes.length ? `${r.message}：${r.changes.join("；")}` : `${r.message}，报告已刷新`);
  } catch (err) {
    toast(err.message, true);
  } finally {
    btn.disabled = false;
  }
});
window.addEventListener("hashchange", () => { closeDrawer(); render(); });

// 轮询文件指纹：在 Obsidian 里改了笔记，页面几秒内自动刷新
setInterval(async () => {
  if (document.hidden || $("#modal").open) return;
  try {
    const { version } = await api("/api/version");
    if (S && version !== S.version) {
      await load();
      toast("知识库有更新，已刷新");
    }
  } catch {
    $("#sync-state").textContent = "⚠ 无法连接服务";
  }
}, 4000);

load().catch((err) => {
  $("#view").innerHTML = `<div class="empty">加载失败：${esc(err.message)}</div>`;
});
