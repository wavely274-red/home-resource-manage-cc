# 🏠 家庭资产管理（Obsidian 本地知识库）

用 **Obsidian 笔记** 管理家里的各种订阅、保险、会员、公共事业缴费、域名、保修、证件……
记录 **到期时间、费用成本、付费周期、付费时间、预算**，并提供提醒、报表、日历订阅。

- **数据完全本地**：每项资产就是一篇 Markdown 笔记（YAML frontmatter），没有数据库、没有云端。
- **Obsidian 里直接看**：Dataview 仪表盘 + 不依赖插件的自动报告。
- **Web 面板 `hrm serve`**：与知识库同源，页面上记账/编辑/新增直接写回笔记，Obsidian 里改了页面自动刷新。
- **命令行 `hrm` 做精确计算**：按真实付费日推算（月末对齐、多币种、缴费期、取消日期），并能记账、写回笔记。
- **对 AI 友好**：结构化 frontmatter + `hrm export` JSON，方便本地大模型 / Claude 查询"下个月要付多少钱"。

```
┌──────────────── Obsidian vault（唯一数据源）────────────────┐
│ 资产/订阅/*.md  资产/保险/*.md  …   预算/2026.md   系统/配置.md │
└──────┬───────────────────┬──────────────────────┬──────────┘
       │ Dataview          │ hrm serve（读/写）     │ hrm CLI（计算 / 写回）
       ▼                   ▼                      ▼
  仪表盘/总览·到期·预算   Web 面板（浏览器/手机/    upcoming · budget · pay · sync
                         Obsidian 内嵌 iframe）
                                         report → 仪表盘/资产报告.md
                                         ics    → 手机/电脑日历提醒
                                         notify → macOS 通知
                                         export → JSON（脚本 / LLM）
```

## 快速开始

```bash
git clone https://github.com/wavely274-red/home-resource-manage-cc.git
cd home-resource-manage-cc
uv sync
uv run hrm list
```

1. 用 Obsidian「打开文件夹作为仓库」选择 `vault/`，里面有 13 条示例资产可以直接看效果。
2. 设置 → 第三方插件 → 安装并启用 **Dataview**，在 Dataview 设置里打开 *Enable JavaScript Queries*。
3. 打开 `首页`。

> [!IMPORTANT]
> **真实数据不要提交到公开仓库。** 推荐把真实知识库放在别处（例如 iCloud 里的 Obsidian 目录），
> 复制 `vault/` 中的 `系统/`、`模板/`、`预算/`、`仪表盘/`、`.obsidian/` 过去，然后设置环境变量：
>
> ```bash
> export HRM_VAULT="$HOME/Library/Mobile Documents/iCloud~md~obsidian/Documents/家庭资产"
> ```

## Web 面板

```bash
uv run hrm serve --open          # http://localhost:8787
```

| 页面 | 内容 |
| --- | --- |
| 总览 | 月均 / 年化 / 当年预计 vs 预算、30 天应付、逾期；接下来要付、即将到期、按分类 |
| 资产 | 搜索与筛选；点开详情可 **记一笔付款**、**编辑**、**在 Obsidian 中打开** |
| 付费日历 | 全年每月要付哪些、多少钱 |
| 预算 | 各预算分类的预算、全年预计、截至今日、已记账、使用率 |

**同源怎么保证**：服务器不缓存任何数据，每次请求都直接读 Markdown；页面写操作只改动 frontmatter 中的对应行或在「付款记录」表格追加一行。
页面每 4 秒检查一次文件指纹，在 Obsidian 里保存后会自动刷新。

**在 Obsidian 里看**：打开 `仪表盘/Web 面板`（内嵌 iframe），或继续使用 Dataview 仪表盘。

> [!WARNING]
> 面板没有登录认证，默认只监听 `127.0.0.1`。想在手机上用，可以 `hrm serve --host <本机 Tailscale IP>`，
> 只在可信的私有网络中这样做。

## 记录一项资产

在 `资产/<分类>/` 下新建笔记并插入模板（`订阅模板` / `保险模板` / `通用资产模板`），或者：

```bash
uv run hrm new 订阅 "Netflix" -s cost=68 -s next_payment=2027-01-08 -s payment_method=信用卡
```

```yaml
---
type: asset
category: 订阅            # 决定所在目录与「按分类」统计
name: iCloud+ 2TB
status: active            # active | paused | cancelled | expired
cost: 68                  # 每期金额
currency: CNY             # 外币需在 系统/配置.md 配置汇率
cycle: monthly            # monthly/yearly/quarterly/… 或 每月/每年、3m、2y、14d、once
start_date: 2023-03-08    # 开始日期（用于统计当年实际支出）
next_payment: 2026-12-08  # 下次付费日
end_date:                 # 合同/保单/证件到期日
pay_until:                # 缴费截止（如保险 20 年缴），之后不再付费
auto_renew: true          # 是否自动扣费/续期
payment_method: Apple ID 余额
remind_days: 3            # 提前几天提醒
budget_category: 数字订阅  # 计入哪个预算分类（缺省为 category）
---
```

正文中的 `## 付款记录` 表格是实际支出流水，`hrm pay` 会自动追加。完整字段说明见 [docs/设计.md](docs/设计.md)。

## 命令一览

| 命令 | 作用 |
| --- | --- |
| `hrm list [-c 分类] [-a]` | 资产清单：费用、周期、下次付费、到期、月均 |
| `hrm upcoming [-d 30] [-e 90]` | 即将付费与到期（含逾期未付） |
| `hrm budget [-y 2026] [-m]` | 年度预算执行；`-m` 显示每月付费日历 |
| `hrm pay <名称> [--amount] [--date] [--note]` | 记一笔付款，推进 next_payment（非自动续费同时顺延 end_date） |
| `hrm sync [-n]` | 自动续费资产的日期顺延写回笔记；到期未续的标记为 expired |
| `hrm report [--sync]` | 生成 `仪表盘/资产报告.md` |
| `hrm ics` | 导出 `仪表盘/家庭资产.ics`，带提前提醒，导入日历 App |
| `hrm notify [--macos]` | 今天该提醒的事项，可弹系统通知 |
| `hrm check [--strict]` | 校验笔记字段 |
| `hrm new <类型> <名称> [-s k=v]` | 从模板新建资产 |
| `hrm export` | 输出 JSON |
| `hrm serve [--open] [-p 8787] [--host]` | 启动 Web 面板 |

全局参数：`--vault <路径>`、`--today YYYY-MM-DD`（以某天为基准预演）。

## 每日自动化（macOS）

`scripts/daily.sh` 依次执行 `report --sync`、`ics`、`notify --macos`。
用 `scripts/com.hrm.daily.plist`（改好路径）放入 `~/Library/LaunchAgents/` 后 `launchctl load`，每天 9 点运行。

## 开发

```bash
uv run pytest
```

代码结构：`src/hrm/dates.py`（周期与日期推算）· `vault.py`（读写笔记）· `core.py`（业务计算）·
`ops.py`（写操作，CLI 与 Web 共用）· `server.py` + `web/`（Web 面板，零依赖、无需构建）·
`report.py` / `ics.py` / `render.py`（输出）· `cli.py`（命令行）。
