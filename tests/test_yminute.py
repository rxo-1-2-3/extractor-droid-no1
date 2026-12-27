"""Yahoo 1分足（core/yminute.py・cli.py minute）。通信はしない。"""
import datetime as dt
import json
import urllib.error

import pytest

import cli
from core import bulk, manifest, store, ychart, yminute
from core.settings import MODES

JST = dt.timezone(dt.timedelta(hours=9))
DAY = dt.date(2026, 12, 24)


def _at(hhmm, day=DAY):
    h, m = map(int, hhmm.split(":"))
    return int(dt.datetime(day.year, day.month, day.day, h, m, tzinfo=JST).timestamp())


def _body(bars, gran="1m"):
    ts, o, h, lo, c, v = zip(*bars) if bars else ((),) * 6
    return json.dumps({"chart": {"error": None, "result": [{
        "meta": {"dataGranularity": gran, "longName": "Test"}, "timestamp": list(ts),
        "indicators": {"quote": [{"open": o, "high": h, "low": lo, "close": c, "volume": v}]}}]}}).encode()


BARS = [(_at("09:01"), 100, 130, 100, 130, 500), (_at("09:00"), 100, 101, 99, 100, 10),
        (_at("09:02"), None, None, None, None, None),
        (_at("15:00", DAY - dt.timedelta(days=1)), 1, 1, 1, 1, 1)]


def test_read_bars_keeps_only_that_day_in_order():
    rows = yminute.read_bars(ychart._extract_result(_body(BARS)), DAY)
    assert [r["時刻"] for r in rows] == ["09:00", "09:01"]
    assert rows[1]["高値"] == 130 and rows[1]["出来高"] == 500


def test_read_bars_refuses_other_granularity():
    with pytest.raises(ValueError, match="1分足ではない"):
        yminute.read_bars(ychart._extract_result(_body(BARS, "1d")), DAY)


@pytest.fixture
def quiet(monkeypatch, tmp_path):
    monkeypatch.setattr(yminute.time, "sleep", lambda s: None)
    monkeypatch.setattr(bulk, "RAW_DIR", str(tmp_path / "out" / "raw"))
    monkeypatch.setattr(store, "register_bulk_file", lambda *a, **k: None)
    monkeypatch.setattr(store, "upsert_prices", lambda *a, **k: pytest.fail("日足の表に1分足を入れた"))


class _Job:
    def __init__(self, tickers, opts=None):
        import threading
        self.tickers, self.opts, self.stop_flag = tickers, opts or {}, threading.Event()
        self.logs, self.failures, self.rows = [], [], 0

    def log(self, level, msg):
        self.logs.append((level, msg))

    def fail(self, code, reason):
        self.failures.append(code)


def test_fetch_one_request_per_code_and_saves_raw(quiet, monkeypatch, tmp_path):
    calls = []

    def fetch(code, rng=None, interval="1d", timeout=20, period1=None, period2=None):
        calls.append((code, interval, period2 - period1))
        return _body(BARS if code == "7203" else [])
    monkeypatch.setattr(ychart, "_fetch", fetch)
    job = _Job(["7203", "7203.T", "285a"], {"yminute_date": "2026-12-24"})
    out = yminute.fetch_yminute(job)
    assert calls == [("7203", "1m", 86400), ("285A", "1m", 86400)]
    df = out["Yahoo1分足_2026-12-24"]
    assert list(df.columns) == yminute.COLUMNS and set(df["証券コード"]) == {"7203"}
    assert job.failures == ["285A"]
    names = [p.name for p in (tmp_path / "out" / "raw").rglob("*.json")]
    assert any("Yahoo1分足_2026-12-24_7203" in n for n in names), names


def test_access_limit_stops_everything(quiet, monkeypatch):
    calls = []

    def fetch(code, **kw):
        calls.append(code)
        raise ychart._AccessBlocked("アクセス制限(429)を検知")
    monkeypatch.setattr(ychart, "_fetch", fetch)
    job = _Job(["1", "2", "3"], {"yminute_date": "2026-12-24"})
    assert yminute.fetch_yminute(job) == {}
    assert calls == ["1"] and job.failures == ["1", "2", "3"]


def test_command_runs_even_when_the_switch_is_off(monkeypatch):
    seen = {}

    def run(mode, tickers, opts, result_json=False):
        seen.update(mode=mode, tickers=tickers, opts=opts, result_json=result_json)
        return 0
    monkeypatch.setattr(cli, "_run_and_print", run)
    monkeypatch.setattr("sys.argv", ["cli.py", "minute", "--tickers", "7203,285A", "--date", "2026-12-24", "--result-json"])
    with pytest.raises(SystemExit) as e:
        raise SystemExit(cli.main())
    assert not e.value.code
    assert seen["mode"] == "yminute" and seen["tickers"] == ["7203.T", "285A.T"] and seen["result_json"]
    assert seen["opts"][MODES["yminute"]["gate"]] is True and seen["opts"]["yminute_date"] == "2026-12-24"
