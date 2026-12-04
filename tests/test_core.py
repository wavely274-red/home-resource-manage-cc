from datetime import date

from hrm import core

TODAY = date(2026, 12, 3)


def test_auto_renew_rolls_forward(make_vault):
    v = make_vault({"a.md": "name: A\ncost: 10\ncycle: monthly\nnext_payment: 2026-10-08\nauto_renew: true"})
    assert core.next_due(v.assets[0], TODAY) == date(2026, 12, 8)


def test_manual_payment_becomes_overdue(make_vault):
    v = make_vault({"a.md": "name: A\ncost: 10\ncycle: monthly\nnext_payment: 2026-11-08\nauto_renew: false"})
    a = v.assets[0]
    assert core.next_due(a, TODAY) == date(2026, 11, 8)
    events = core.upcoming_events(v.assets, v.config, TODAY, 40)
    assert events[0].date < TODAY  # 逾期项排在最前
    # 逾期的 11 月 + 7 天提醒期内的 12 月都要提醒
    assert [e.date for e in core.reminders(v.assets, v.config, TODAY)] == [date(2026, 11, 8), date(2026, 12, 8)]


def test_pay_until_stops_payments_but_not_coverage(make_vault):
    v = make_vault({"a.md": """
        name: 重疾
        cost: 1000
        cycle: yearly
        start_date: 2007-04-10
        next_payment: 2027-04-10
        pay_until: 2026-04-10
    """})
    a = v.assets[0]
    assert core.next_due(a, TODAY) is None
    assert core.monthly_cost(a, v.config, TODAY) == 0
    assert core.projected_payments(a, date(2026, 1, 1), date(2026, 12, 31), TODAY) == [date(2026, 4, 10)]


def test_cancelled_counts_until_cancel_date(make_vault):
    v = make_vault({"a.md": """
        name: 视频
        status: cancelled
        cost: 30
        cycle: monthly
        start_date: 2025-01-15
        cancel_date: 2026-06-30
    """})
    pays = core.projected_payments(v.assets[0], date(2026, 1, 1), date(2026, 12, 31), TODAY)
    assert len(pays) == 6
    assert core.next_due(v.assets[0], TODAY) is None


def test_start_date_limits_projection(make_vault):
    v = make_vault({"a.md": "name: A\ncost: 10\ncycle: monthly\nstart_date: 2026-10-20\nnext_payment: 2026-12-20"})
    pays = core.projected_payments(v.assets[0], date(2026, 1, 1), date(2026, 12, 31), TODAY)
    assert pays == [date(2026, 10, 20), date(2026, 11, 20), date(2026, 12, 20)]


def test_auto_renew_expiry_rolls_forward(make_vault):
    v = make_vault({"a.md": "name: A\ncost: 10\ncycle: yearly\nend_date: 2026-01-04\nauto_renew: true"})
    assert core.expiry(v.assets[0], TODAY) == date(2027, 1, 4)


def test_expiry_uses_asset_remind_days(make_vault):
    v = make_vault({"p.md": "name: 护照\ncost: 0\ncycle: once\nend_date: 2027-05-30\nremind_days: 180"})
    events = core.upcoming_events(v.assets, v.config, TODAY, days=30, expiry_days=90)
    assert [(e.kind, e.date) for e in events] == [("expiry", date(2027, 5, 30))]


def test_budget_with_fx_and_records(make_vault):
    v = make_vault(
        {
            "a.md": "name: A\ncost: 20\ncurrency: USD\ncycle: monthly\nstart_date: 2026-01-20\nbudget_category: 数字",
            "b.md": "name: B\ncost: 100\ncycle: yearly\nnext_payment: 2027-03-01\nstart_date: 2020-03-01",
        },
        budget="type: budget\nyear: 2026\ncategories:\n  数字: 2000",
        config="base_currency: CNY\nfx:\n  USD: 7",
    )
    (v.root / v.assets[1].path).write_text(
        (v.root / v.assets[1].path).read_text() + "\n## 付款记录\n| 日期 | 金额 | 备注 |\n| --- | --- | --- |\n| 2026-03-02 | 98 | 折扣 |\n",
        encoding="utf-8",
    )
    v._assets = None
    rows = {r.category: r for r in core.budget_rows(v.assets, v.config, 2026, TODAY, v.budgets()[2026])}
    assert rows["数字"].projected == 20 * 7 * 12
    assert rows["数字"].usage == 1680 / 2000
    assert rows["未分类"].projected == 100  # 根目录下、未填 budget_category 的资产
    assert rows["未分类"].recorded == 98


def test_once_without_next_payment_is_not_overdue(make_vault):
    v = make_vault({"a.md": "name: A\ncost: 1999\ncycle: once\nstart_date: 2025-06-18\nend_date: 2028-06-18"})
    a = v.assets[0]
    assert core.next_due(a, TODAY) is None
    assert core.projected_payments(a, date(2025, 1, 1), date(2025, 12, 31), TODAY) == [date(2025, 6, 18)]


def test_issues_reported(make_vault):
    v = make_vault({"a.md": "name: A\ncost: abc\ncycle: sometimes\nstatus: weird\nnext_payment: soon\ncurrency: XYZ"})
    joined = " ".join(v.assets[0].issues)
    for word in ("金额", "周期", "status", "next_payment", "XYZ"):
        assert word in joined
