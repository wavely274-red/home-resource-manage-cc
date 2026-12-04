import json
import threading
import urllib.error
import urllib.request
from datetime import date

import pytest

from hrm.server import HrmServer
from hrm.vault import Vault


@pytest.fixture
def server(demo_vault):
    httpd = HrmServer(demo_vault, "127.0.0.1", 0, date(2026, 12, 3))
    t = threading.Thread(target=httpd.serve_forever, daemon=True)
    t.start()
    yield f"http://127.0.0.1:{httpd.server_port}", demo_vault
    httpd.shutdown()
    httpd.server_close()


def call(url, body=None, headers=None):
    data = json.dumps(body).encode() if body is not None else None
    h = {"Content-Type": "application/json"} if body is not None else {}
    h.update(headers or {})
    req = urllib.request.Request(url, data=data, headers=h, method="POST" if body is not None else "GET")
    try:
        with urllib.request.urlopen(req) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, json.loads(e.read())


def test_state_matches_cli_numbers(server):
    base, _ = server
    code, s = call(f"{base}/api/state")
    assert code == 200
    assert s["kpi"]["monthly"] == 1923.37
    assert s["kpi"]["projected"] == 23260.4
    assert s["templates"] == ["保险", "订阅", "通用资产"]
    assert {e["name"] for e in s["events"]} >= {"iCloud+ 2TB", "车险（交强+商业）", "本人护照"}
    assert len(s["cashflow"]) == 12


def test_static_and_detail(server):
    base, _ = server
    with urllib.request.urlopen(f"{base}/") as r:
        assert b"<title>" in r.read()
    code, a = call(f"{base}/api/asset?id=" + urllib.request.quote("资产/保险/车险.md"))
    assert code == 200 and "续保前比价" in a["body"]


def test_pay_update_create_write_back(server):
    base, root = server
    v0 = call(f"{base}/api/version")[1]["version"]
    assert call(f"{base}/api/asset/pay", {"id": "资产/保险/车险.md", "amount": 4100, "note": "a|b"})[0] == 200
    assert call(f"{base}/api/asset/update", {"id": "资产/订阅/iCloud+.md", "fields": {"cost": 90, "auto_renew": "false"}})[0] == 200
    code, r = call(f"{base}/api/asset/create", {"kind": "订阅", "name": "Netflix", "fields": {"cost": "68", "cycle": "monthly"}})
    assert code == 200 and r["id"] == "资产/订阅/Netflix.md"
    assert call(f"{base}/api/version")[1]["version"] != v0

    v = Vault(root)
    car = v.find_asset("车险")
    assert car.next_payment == date(2027, 12, 20) and car.payments[-1].note == "a／b"
    icloud = v.find_asset("iCloud+")
    assert icloud.cost == 90 and icloud.auto_renew is False
    assert v.find_asset("Netflix").cost == 68


def test_rejects_bad_input(server):
    base, _ = server
    assert call(f"{base}/api/asset/update", {"id": "资产/订阅/iCloud+.md", "fields": {"cycle": "sometimes"}})[0] == 400
    assert call(f"{base}/api/asset/update", {"id": "资产/订阅/iCloud+.md", "fields": {"type": "x"}})[0] == 400
    assert call(f"{base}/api/asset/update", {"id": "../系统/配置.md", "fields": {"name": "x"}})[0] == 400
    assert call(f"{base}/api/asset/update", {"id": "资产/不存在.md", "fields": {"name": "x"}})[0] == 404
    assert call(f"{base}/api/asset/create", {"kind": "订阅", "name": "iCloud+"})[0] == 400  # 已存在
    assert call(f"{base}/api/asset/create", {"kind": "通用资产", "name": "x", "category": "../etc"})[0] == 400


def test_rejects_cross_site_writes(server):
    base, _ = server
    code, _ = call(f"{base}/api/sync", {}, headers={"Origin": "https://evil.example"})
    assert code == 403
    code, _ = call(f"{base}/api/state", headers={"Host": "evil.example"})
    assert code == 403
    req = urllib.request.Request(f"{base}/api/sync", data=b"a=1", method="POST",
                                 headers={"Content-Type": "application/x-www-form-urlencoded"})
    with pytest.raises(urllib.error.HTTPError) as exc:
        urllib.request.urlopen(req)
    assert exc.value.code == 400
