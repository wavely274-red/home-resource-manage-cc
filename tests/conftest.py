from __future__ import annotations

import shutil
import textwrap
from pathlib import Path

import pytest

from hrm.vault import Vault

REPO_VAULT = Path(__file__).resolve().parent.parent / "vault"


@pytest.fixture
def demo_vault(tmp_path: Path) -> Path:
    """仓库自带示例知识库的副本，可随意修改。"""
    dest = tmp_path / "vault"
    shutil.copytree(REPO_VAULT, dest)
    return dest


@pytest.fixture
def make_vault(tmp_path: Path):
    """用若干 frontmatter 片段构造一个最小知识库。"""

    def _make(assets: dict[str, str], budget: str | None = None, config: str | None = None) -> Vault:
        root = tmp_path / "v"
        (root / "资产").mkdir(parents=True)
        for rel, fm in assets.items():
            p = root / "资产" / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text(f"---\ntype: asset\n{textwrap.dedent(fm).strip()}\n---\n\n# {p.stem}\n", encoding="utf-8")
        if budget:
            (root / "预算").mkdir()
            (root / "预算" / "b.md").write_text(f"---\n{textwrap.dedent(budget).strip()}\n---\n", encoding="utf-8")
        if config:
            (root / "系统").mkdir()
            (root / "系统" / "配置.md").write_text(f"---\n{textwrap.dedent(config).strip()}\n---\n", encoding="utf-8")
        return Vault(root)

    return _make
