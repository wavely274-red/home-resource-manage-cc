#!/bin/zsh
# 每日任务：顺延自动续费 → 生成报告 → 导出日历 → 系统通知
set -euo pipefail
cd "$(dirname "$0")/.."
export PATH="/opt/homebrew/bin:/usr/local/bin:$HOME/.local/bin:$PATH"
uv run --quiet hrm report --sync
uv run --quiet hrm ics
uv run --quiet hrm notify --macos
