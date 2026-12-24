"""更新されたら自動で抽出（core/autoget.py）。時刻と応答を差し替えて、通信せずに確かめる。"""

import io
import urllib.error
from datetime import date, datetime
from types import SimpleNamespace

import pytest

from core import autoget, bulk
from core.settings import DEFAULT_SETTINGS, MODES

CFG = {"autoget_enabled": True, "autoget_interval_min": 20, "autoget_codes": []}
THU = date(2026, 12, 24)


def biz(d):
    return d.weekday() < 5


def at(hhmm, day=THU):
    h, m = map(int, hhmm.split(":"))
    return datetime(day.year, day.month, day.day, h, m)


@pytest.fixture
def env(tmp_path, monkeypatch):
    """見張りを1件・時刻を無しにして、取得の開始を控える。"""
    e = SimpleNamespace(sig="A", probes=0, started=[], busy=False)

    def probe(today):
        e.probes += 1
        if isinstance(e.sig, Exception):
            raise e.sig
        return e.sig

    def start(mode, opts, done):
        if e.busy:
            return None
        e.started.append((mode, opts, done))
        return SimpleNamespace(id=f"j{len(e.started)}")
    e.tick = lambda now, cfg=CFG: autoget.tick(cfg, now, start, biz)
    e.finish = lambda state="done", note="": e.started[-1][2](SimpleNamespace(id="j", state=state, note=note))
    monkeypatch.setattr(autoget, "STATE_PATH", str(tmp_path / "state.json"))
    monkeypatch.setattr(autoget, "TIMES", [])
    monkeypatch.setattr(autoget, "WATCHES",
                        [("x", "試験", "taisyaku", [("16:00", "23:50")], "biz", probe, {"a": 1})])
    return e


def test_更新されたときだけ取る(env):
    assert env.tick(at("18:00")) == "x"
    env.finish()
    assert env.tick(at("18:30")) is None and env.probes == 2         # 見たが変わっていない
    env.sig = "B"
    assert env.tick(at("19:00")) == "x"
    assert [s[:2] for s in env.started] == [("taisyaku", {"a": 1, "list_mode": "batch_list_evening"})] * 2


def test_間隔と時間帯と休業日を守る(env):
    env.tick(at("18:00")); env.finish()
    env.tick(at("18:10"))
    env.tick(at("18:30"), {**CFG, "autoget_interval_min": 60})
    env.tick(at("15:00"))
    env.tick(at("18:00", date(2026, 12, 26)))
    assert env.probes == 1


def test_ほかの取得が動いていたら次の回に取る(env):
    env.busy = True
    assert env.tick(at("18:00")) is None
    env.busy = False
    assert env.tick(at("18:00")) == "x"


def test_失敗したら取り直し3回で止める(env):
    for i, t in enumerate(("17:00", "17:30", "18:00")):
        assert env.tick(at(t)) == "x", i
        env.finish("error", "全件取得失敗")
    assert env.tick(at("18:30")) is None
    env.sig = "B"
    assert env.tick(at("19:00")) == "x"


def test_まだ出ていなければ取らない(env):
    env.sig = ""
    assert env.tick(at("18:00")) is None and not env.started
    assert autoget.load_state()["watch"]["x"]["result"] == "まだ出ていません"


def test_アクセス制限を受けたらその日は見に行かない(env):
    env.sig = RuntimeError("アクセス制限(403)を検知")
    env.tick(at("18:00")); env.tick(at("20:00"))
    assert env.probes == 1
    env.sig = "A"
    assert env.tick(at("18:00", date(2026, 12, 25))) == "x"


def test_壊れた状態ファイルでも動く(env):
    with open(autoget.STATE_PATH, "w", encoding="utf-8") as f:
        f.write("{")
    assert env.tick(at("18:00")) == "x"


def test_決まった時刻は1日1回で遅れても追いかける(env, monkeypatch):
    monkeypatch.setattr(autoget, "WATCHES", [])
    monkeypatch.setattr(autoget, "TIMES", [("11:50", "12:25", "batch_list_am_close", "biz", ["pts", "merge"])])
    assert env.tick(at("11:49")) is None
    env.busy = True
    assert env.tick(at("11:50")) is None
    env.busy = False
    assert env.tick(at("12:10")) == "11:50"
    assert env.started[0][:2] == ("batch_list_am_close", {"batch_include": ["pts", "merge"]})
    assert env.tick(at("12:20")) is None
    assert env.tick(at("12:26", date(2026, 12, 25))) is None


def test_夜間の分は土曜の朝に取り月曜の朝は取らない(env, monkeypatch):
    monkeypatch.setattr(autoget, "WATCHES", [])
    monkeypatch.setattr(autoget, "TIMES", [("06:20", "08:30", "batch_list_morning", "after", ["kabutan_night"])])
    assert env.tick(at("06:20", date(2026, 12, 28))) is None
    assert env.tick(at("06:20", date(2026, 12, 26))) == "06:20"


def test_銘柄が多いと銘柄ごとの取得は1日1回():
    inc = ["pts", "jpxquote", "jpxdetail"]
    few, many = {"autoget_codes": ["7203.T"]}, {"autoget_codes": [str(i) for i in range(1000, 1300)]}
    assert autoget.include_for({}, "09:20", inc) == ["pts"]
    assert autoget.include_for(few, "09:20", inc) == inc
    assert autoget.include_for(many, "09:20", inc) == ["pts"]
    assert autoget.include_for(many, "15:50", inc) == ["pts", "jpxquote"]


def test_表の中身はモードと項目に合っている():
    for _k, _n, mode, win, rule, _p, opts in autoget.WATCHES:
        assert mode in MODES and rule in ("biz", "after") and all(a < b for a, b in win)
        assert set(opts.get("include", [])) <= set(bulk.MODE_ITEMS.get(mode, []))
    for a, until, mode, _r, include in autoget.TIMES:
        assert a < until and set(include) <= set(MODES[mode]["batch_modes"]), a


class _Res(io.BytesIO):
    def __init__(self, headers):
        super().__init__(b"")
        self.headers = headers


def test_HEADで更新日時を見て無ければ本体を読む(monkeypatch):
    monkeypatch.setattr(bulk, "_throttle", lambda u: None)
    monkeypatch.setattr(bulk, "_get", lambda u, **k: b"body")
    box = {}

    def opener(req, timeout=0):
        assert req.get_method() == "HEAD"
        if isinstance(box["r"], Exception):
            raise box["r"]
        return _Res(box["r"])
    monkeypatch.setattr(autoget.urllib.request, "urlopen", opener)
    box["r"] = {"Last-Modified": "A"}
    assert "A" in autoget._head("https://e.example/x")
    box["r"] = {}
    assert autoget._head("https://e.example/x") == autoget._sha(b"body")
    box["r"] = urllib.error.HTTPError("u", 405, "", {}, None)
    assert autoget._head("https://e.example/x") == autoget._sha(b"body")
    box["r"] = urllib.error.HTTPError("u", 403, "", {}, None)
    with pytest.raises(RuntimeError, match="アクセス制限"):
        autoget._head("https://e.example/x")


def test_Japannextは前営業日の夜の分が出たときだけ変わる(monkeypatch):
    seen = []

    def get(url, timeout=0):
        seen.append(url)
        raise urllib.error.HTTPError(url, 404, "", {}, None)
    monkeypatch.setattr(bulk, "_get", get)
    probe = autoget._probe_jpts("FSA四本値_夜", True)
    assert probe(date(2026, 12, 25)) == "" and "NGHT_2026-12-24" in seen[0]
    monkeypatch.setattr(bulk, "_get", lambda u, timeout=0: b"code,price\n1301,1\n")
    assert probe(date(2026, 12, 25)).startswith("2026-12-24|")


def test_各取得先の見方は中身が変わると変わる(monkeypatch):
    box = {"n": 1}
    monkeypatch.setattr(bulk, "_throttle", lambda u: None)
    monkeypatch.setattr(bulk, "_jax_api_json", lambda *a: (
        {"count": 1, "results": [{"symbol": "1301", "base_px": box["n"]}]}, "u"))
    monkeypatch.setattr(bulk, "_odx_list", lambda: ("t", [(str(box["n"]), "p")]))
    monkeypatch.setattr(bulk, "_odx_json", lambda u: {"filename": "f", "updatetime": "t"})
    monkeypatch.setattr(autoget, "_head", lambda u: f"{u}{box['n']}")
    monkeypatch.setattr(bulk, "_get", lambda u, **k: (
        '<table id="sort"><tr><th>コード</th><th>残高割合</th></tr>'
        f'<tr><td>1301</td><td>{box["n"]}</td></tr></table>').encode())
    for probe in (autoget._probe_jax(0), autoget._probe_odx, autoget._probe_taisyaku,
                  autoget._probe_jpxnews, autoget._probe_karauri):
        box["n"] = 1
        a, again = probe(THU), probe(THU)
        box["n"] = 2
        assert a and a == again and probe(THU) != a


def test_TDnetは件数が増えると変わる(monkeypatch):
    def page(n):
        return (f'<div class="kaijiSum">1～1件&nbsp;/&nbsp;全{n}件</div><table><tr>'
                '<td class="oddnew-L kjTime">15:00</td><td class="oddnew-M kjCode">13010</td>'
                '<td class="oddnew-M kjName">極洋</td><td class="oddnew-M kjTitle"><a href="a.pdf">題</a></td>'
                '</tr></table>').encode()
    box = {"n": 1}
    monkeypatch.setattr(bulk, "_get", lambda u, **k: page(box["n"]))
    a = autoget._probe_tdnet(THU)
    box["n"] = 2
    assert a and autoget._probe_tdnet(THU) != a


def test_既定はオフで画面から入り切りできる(tmp_path, monkeypatch):
    import app as A
    monkeypatch.setattr(autoget, "STATE_PATH", str(tmp_path / "s.json"))
    assert DEFAULT_SETTINGS["autoget_enabled"] is False
    c = A.app.test_client()
    assert c.get("/api/autoget/status").get_json()["enabled"] is False
    d = c.post("/api/autoget", json={"enabled": True, "codes": ["7203", "7203", "130A"]}).get_json()
    assert d["enabled"] is True and d["codes"] == 2
    assert A._auto_tickers("batch_list") == ["7203.T", "130A.T"]
    assert A._auto_tickers("taisyaku") == ["BULK"]
    assert c.post("/api/autoget", json={"enabled": "yes"}).status_code == 400


def test_本体から始めて終わりまで記録する(tmp_path, monkeypatch):
    """app.py のつなぎ：ゲートを開けて動かし、終わったら知らせる。"""
    import threading

    import app as A
    ended = threading.Event()
    got = {}

    def fake_run(job):
        got.update(mode=job.mode, opts=job.opts)
        job.finish("done")
    monkeypatch.setattr(A, "run_job", fake_run)
    monkeypatch.setattr(A.jobmod, "running_job", lambda: None)
    job = A._autoget_start("odx", {"include": ["x"]}, lambda j: ended.set())
    assert job and ended.wait(5)
    assert got["mode"] == "odx" and got["opts"]["odx_enabled"] is True and got["opts"]["include"] == ["x"]
    monkeypatch.setattr(A.jobmod, "running_job", lambda: job)
    assert A._autoget_start("odx", {}, lambda j: None) is None
