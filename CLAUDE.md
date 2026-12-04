# 家庭资产管理 — 代理须知

- 数据源是 Obsidian 知识库（默认 `vault/`，或 `$HRM_VAULT`）。资产笔记在 `资产/<分类>/`，frontmatter `type: asset`；字段定义见 `docs/设计.md`。
- 新增资产优先用 `uv run hrm new <类型> <名称> -s key=value`；记账用 `uv run hrm pay <名称>`，不要手改 `next_payment`。
- 手动编辑 frontmatter 后运行 `uv run hrm check --strict` 校验。
- 回答「最近要付什么 / 预算还剩多少」时，以 `uv run hrm upcoming` / `uv run hrm budget` / `uv run hrm export` 的结果为准，不要自己心算日期。
- 不要在笔记中写入密码、完整卡号、证件号码。
- `仪表盘/资产报告.md` 是生成物，修改请改 `src/hrm/report.py`。
- 写操作逻辑放在 `src/hrm/ops.py`，CLI（`cli.py`）与 Web（`server.py` + `web/`）都调用它，不要各写一份。
- 改代码后运行 `uv run pytest`。
