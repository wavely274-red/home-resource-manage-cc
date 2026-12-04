from datetime import date

from hrm.cli import main
from hrm.vault import Vault, append_payment_row, parse_payments, set_frontmatter_field, split_frontmatter


def run(vault, *args):
    return main(["--vault", str(vault), "--today", "2026-12-03", *args])


def test_demo_vault_is_clean(demo_vault, capsys):
    assert run(demo_vault, "check", "--strict") == 0
    assert "没有问题" in capsys.readouterr().out


def test_read_only_commands(demo_vault, capsys):
    for cmd in (["list", "-a"], ["upcoming"], ["budget", "-m"], ["notify"], ["export"]):
        assert run(demo_vault, *cmd) == 0
    out = capsys.readouterr().out
    assert "iCloud+ 2TB" in out and "车险" in out


def test_pay_records_and_advances(demo_vault):
    assert run(demo_vault, "pay", "车险", "--amount", "4100", "--note", "续保") == 0
    v = Vault(demo_vault)
    a = v.find_asset("车险")
    assert a.next_payment == date(2027, 12, 20)
    assert a.end_date == date(2027, 12, 20)  # 非自动续费：付款即续约
    assert a.payments[-1].amount == 4100 and a.payments[-1].note == "续保"
    assert len(a.payments) == 2


def test_pay_once_clears_next_payment(demo_vault):
    note = demo_vault / "资产" / "保修" / "MacBook-AppleCare.md"
    note.write_text(note.read_text().replace("next_payment:\n", "next_payment: 2026-12-10\n"))
    run(demo_vault, "pay", "AppleCare")
    assert Vault(demo_vault).find_asset("AppleCare").next_payment is None


def test_sync_rolls_auto_renew(demo_vault, capsys):
    run(demo_vault, "sync")
    assert "手机套餐" in capsys.readouterr().out
    assert Vault(demo_vault).find_asset("手机套餐").next_payment == date(2027, 1, 1)


def test_sync_marks_expired(make_vault):
    v = make_vault({"a.md": "name: A\ncost: 10\ncycle: yearly\nnext_payment: 2026-11-01\nend_date: 2026-11-01"})
    main(["--vault", str(v.root), "--today", "2026-12-03", "sync"])
    assert Vault(v.root).assets[0].status == "expired"


def test_new_from_template(demo_vault):
    assert run(demo_vault, "new", "订阅", "Netflix", "-s", "cost=68", "-s", "next_payment=2027-01-08") == 0
    a = Vault(demo_vault).find_asset("Netflix")
    assert a.path.as_posix() == "资产/订阅/Netflix.md"
    assert a.cost == 68 and a.next_payment == date(2027, 1, 8) and a.category == "订阅"
    assert run(demo_vault, "new", "贷款", "房贷") == 0
    assert Vault(demo_vault).find_asset("房贷").category == "贷款"


def test_report_and_ics(demo_vault):
    run(demo_vault, "report")
    report = (demo_vault / "仪表盘" / "资产报告.md").read_text()
    assert "## 2026 年预算执行" in report and "[[资产/订阅/iCloud+\\|iCloud+ 2TB]]" in report
    run(demo_vault, "ics")
    ics = (demo_vault / "仪表盘" / "家庭资产.ics").read_bytes()
    assert ics.startswith(b"BEGIN:VCALENDAR\r\n")
    assert all(len(line) <= 75 for line in ics.split(b"\r\n"))
    ics.decode("utf-8")  # 折行不能切坏多字节字符


def test_set_frontmatter_preserves_other_lines():
    text = "---\nname: A  # 注释\nnext_payment: 2026-01-01\n---\nbody\n"
    out = set_frontmatter_field(text, "next_payment", date(2026, 2, 1))
    assert "name: A  # 注释" in out and "next_payment: 2026-02-01" in out and out.endswith("body\n")
    out = set_frontmatter_field(out, "status", "expired")
    assert split_frontmatter(out)[0]["status"] == "expired"


def test_append_payment_row_creates_section():
    text = "---\na: 1\n---\n# T\n"
    out = append_payment_row(text, date(2026, 1, 2), 12.5, "x")
    out = append_payment_row(out, date(2026, 2, 2), 13)
    assert [(p.date.month, p.amount) for p in parse_payments(out)] == [(1, 12.5), (2, 13)]


def test_append_payment_row_keeps_following_sections():
    text = "# T\n## 付款记录\n| 日期 | 金额 | 备注 |\n| --- | --- | --- |\n| 2026-01-01 | 1 |  |\n\n## 其他\n内容\n"
    out = append_payment_row(text, date(2026, 2, 1), 2)
    assert out.index("2026-02-01") < out.index("## 其他")
    assert len(parse_payments(out)) == 2
