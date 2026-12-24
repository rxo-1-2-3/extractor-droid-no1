# -*- coding: utf-8 -*-
"""更新されていなかったデータの取り直し（15分おき・原因次第）と、エラーの代替えのファイル（2026-12-24）。

core/freshness.py … 前に取った表と比べる（中身が同じ・日付が前の日のまま・いつもと違う）
core/refetch.py …… 原因ごとに、取り直すか・いつまでか を決め、15分おきに取り直す
core/altfiles.py …… エラーの表のファイル名・サイト名・列と、代わりに使える表（列と値の一致）
core/runreport.py … 取得が終わったときのまとめ（画面のログの下・取れなかった項目のページ）
"""

import json
import threading
from datetime import date, datetime, timedelta
from types import SimpleNamespace

import pandas as pd
import pytest

from core import altfiles, freshness, jobs, refetch, runner, runreport, store
from core.settings import MODES

BIZ = lambda d: d.weekday() < 5                     # noqa: E731（土日だけ休み）
WED = datetime(2026, 12, 23, 14, 0)                 # 水曜
THU = datetime(2026, 12, 24, 14, 0)


def _job(mode, tickers=("BULK",)):
    logs = []
    return SimpleNamespace(mode=mode, tickers=list(tickers), logs=logs, freshness=[], _fetched_sheets=set(),
                           log=lambda lv, m: logs.append((lv, m)), opts={})


def _df(n=30, close=100, date_="2026-12-23", extra=True):
    rows = [{"証券コード": str(1300 + i), "銘柄名": f"銘柄{i}", "日付": date_, "終値": close + i, "出来高": 1000 + i}
            for i in range(n)]
    df = pd.DataFrame(rows)
    return df if extra else df.drop(columns=["出来高"])


# ── A 単体：更新されているか（freshness）───────────────────────────────────
class TestFreshness:
    def test_はじめては比べない(self):
        assert freshness.observe(_job("taisyaku"), {"表": _df()}, now=WED) == []
        st = freshness.load_state()["taisyaku|表"]
        assert st["rows"] == 30 and st["date"] == "2026-12-23" and st["sample"]

    def test_中身が同じ(self):
        freshness.observe(_job("taisyaku"), {"表": _df()}, now=WED)
        got = freshness.observe(_job("taisyaku"), {"表": _df()}, now=WED + timedelta(minutes=20))
        assert [g["kind"] for g in got] == ["中身が同じ"]

    def test_中身が変われば更新されたとして記録を新しくする(self):
        freshness.observe(_job("taisyaku"), {"表": _df()}, now=WED)
        assert freshness.observe(_job("taisyaku"), {"表": _df(close=200)}, now=WED + timedelta(hours=1)) == []
        assert freshness.load_state()["taisyaku|表"]["example"][3] == "200"

    def test_前の日に取ったときと日付が同じ(self):
        freshness.observe(_job("taisyaku"), {"表": _df(date_="2026-12-23")}, now=WED)
        got = freshness.observe(_job("taisyaku"), {"表": _df(close=101, date_="2026-12-23")}, now=THU)
        assert [g["kind"] for g in got] == ["日付が同じ"] and "2026-12-23" in got[0]["detail"]

    def test_同じ日の取り直しで日付が同じなのは更新あり(self):
        freshness.observe(_job("pts"), {"表": _df(date_="2026-12-24")}, now=THU)
        assert freshness.observe(_job("pts"), {"表": _df(close=101, date_="2026-12-24")},
                                 now=THU + timedelta(minutes=15)) == []

    def test_行が大きく減った・列が無い・空はいつもと違う(self):
        freshness.observe(_job("jax"), {"a": _df(), "b": _df(), "c": _df()}, now=WED)
        got = freshness.observe(_job("jax"), {"a": _df(n=5), "b": _df(close=1, extra=False),
                                              "c": pd.DataFrame([{"Message": "取得できませんでした（HTTP 500）"}])},
                                now=THU)
        kinds = {g["sheet"]: (g["kind"], g["detail"]) for g in got}
        assert kinds["a"][0] == kinds["b"][0] == kinds["c"][0] == "いつもと違う"
        assert "前 30 行 → 今 5 行" in kinds["a"][1] and "出来高" in kinds["b"][1] and "空" in kinds["c"][1]
        assert freshness.load_state()["jax|a"]["rows"] == 30       # 前の正しい表を残す

    def test_比べないもの(self):
        j = _job("jax")
        freshness.observe(j, {"x_整形": _df(), "一括抽出サマリー": _df(),
                              "m": pd.DataFrame([{"Message": "データなし"}])}, now=WED)
        assert freshness.load_state() == {}

    def test_日付入りのシート名は日をまたいで比べる(self):
        freshness.observe(_job("tdnet"), {"TDnet_20261223": _df()}, now=WED)
        got = freshness.observe(_job("tdnet"), {"TDnet_20261224": _df()}, now=THU)
        assert got and got[0]["kind"] == "中身が同じ" and got[0]["key"] == "TDnet_<日付>"

    def test_Japannext詳細は項目名で取り直す(self):
        assert freshness.item_name("jpts", "Japannext_2026-12-24_FSA四本値_昼") == "FSA四本値_昼"
        assert freshness.item_name("jpts", "JN20261224_トップランキング_Uマーケット昼") == "トップランキング_Uマーケット昼"

    def test_今日より後の日付は新しさに数えない(self):
        df = pd.DataFrame([{"基準日": "2027-01-15"}, {"基準日": "2026-12-20"}])
        assert freshness.newest_date(df, date(2026, 12, 24))[0] == "2026-12-20"

    def test_ログに出す(self):
        freshness.observe(_job("taisyaku"), {"表": _df()}, now=WED)
        j = _job("taisyaku")
        freshness.observe(j, {"表": _df()}, now=WED + timedelta(minutes=1))
        assert any("[更新の確かめ] 表：中身が同じ" in m for _l, m in j.logs) and len(j.freshness) == 1


# ── A 単体：原因次第で取り直すか（refetch.decide）─────────────────────────────
def _f(mode, sheet="表", kind="中身が同じ", detail="", tickers=()):
    return {"mode": mode, "sheet": sheet, "kind": kind, "detail": detail, "tickers": list(tickers)}


class TestDecide:
    def test_休業日は取り直さない(self):
        d = refetch.decide(_f("taisyaku"), datetime(2026, 12, 26, 18, 0), BIZ)       # 土曜
        assert not d["retry"] and d["cause"] == "休業日"

    def test_公開の時間より前なら始まりから(self):
        d = refetch.decide(_f("taisyaku"), datetime(2026, 12, 24, 14, 0), BIZ)
        assert d["retry"] and d["cause"] == "公開の時間より前"
        assert d["next_at"] == "2026-12-24T16:00:00" and d["until"] == "2026-12-24T23:50:00"

    def test_公開の時間帯の中なら15分おき(self):
        d = refetch.decide(_f("karauri"), datetime(2026, 12, 24, 18, 0), BIZ)
        assert d["retry"] and d["next_at"] == "2026-12-24T18:15:00" and d["until"] == "2026-12-24T23:50:00"

    def test_間隔は設定で変えられるが10分より短くしない(self):
        d = refetch.decide(_f("karauri"), datetime(2026, 12, 24, 18, 0), BIZ, {"refetch_interval_min": 3})
        assert d["next_at"] == "2026-12-24T18:10:00"

    def test_時間帯を過ぎたら取り直さない(self):
        d = refetch.decide(_f("tvscan"), datetime(2026, 12, 24, 17, 0), BIZ)
        assert not d["retry"] and d["cause"] == "公開の時間帯を過ぎた"

    def test_更新の時間が分からない取得先は取り直さない(self):
        d = refetch.decide(_f("jpx", "月報"), THU, BIZ)
        assert not d["retry"] and d["cause"] == "更新の時間が分からない"

    def test_いつもと違うは4回まで(self):
        d = refetch.decide(_f("jpx", "x", "いつもと違う", "行が大きく減りました"), THU, BIZ)
        assert d["retry"] and d["max_tries"] == 4 and d["until"] == "2026-12-24T15:00:00"

    def test_列が無いのは取り直さない(self):
        d = refetch.decide(_f("jax", "x", "いつもと違う", "前にあった列がありません：出来高"), THU, BIZ)
        assert not d["retry"] and d["cause"] == "取得先の形が変わった"

    def test_銘柄が多いと取り直さない(self):
        d = refetch.decide(_f("jpxquote", tickers=[str(i) for i in range(201)]), THU.replace(hour=10), BIZ)
        assert not d["retry"] and d["cause"] == "銘柄が多い"

    def test_シートで時間帯が違う(self):
        jp = refetch.decide(_f("jpts", "Japannext_2026-12-24_FSA四本値_昼"), THU, BIZ)
        assert jp["next_at"] == "2026-12-24T17:00:00"
        night = refetch.decide(_f("kabutan_night", "PTS夜_値上がり率"), datetime(2026, 12, 25, 3, 0), BIZ)
        assert night["retry"] and night["until"] == "2026-12-25T06:15:00"            # 前の日が営業日
        mon = refetch.decide(_f("kabutan_night", "PTS夜_値上がり率"), datetime(2026, 12, 28, 3, 0), BIZ)
        assert mon["next_at"] == "2026-12-28T16:30:00"       # 前の日は日曜。月曜の夜の取引（16:30〜）から
        day = refetch.decide(_f("jax", "JAX_全銘柄_デイ"), THU.replace(hour=8), BIZ)
        assert day["until"] == "2026-12-24T10:00:00"


# ── B 結合：予定を作る・進める・終える（refetch.plan / tick）──────────────────
class TestPlan:
    def test_予定を作り_時刻が来たらその表だけ取り直す(self):
        j = _job("jax")
        out = refetch.plan(j, [_f("jax", "JAX_全銘柄_ナイト")], now=THU.replace(hour=17), is_business=BIZ, cfg={})
        assert out[0]["retry"] and refetch.status()["plans"][0]["sheet"] == "JAX_全銘柄_ナイト"
        assert refetch.due(THU.replace(hour=17, minute=5)) == []
        assert refetch.due(THU.replace(hour=17, minute=15)) == [("jax", ["JAX_全銘柄_ナイト"], [])]
        started = []

        def start(mode, tickers, opts, on_finish):
            started.append((mode, tickers, opts))
            return SimpleNamespace(log=lambda *a: None)
        assert refetch.tick(THU.replace(hour=17, minute=15), start, {}) == "jax"
        mode, tickers, opts = started[0]
        assert mode == "jax" and tickers == ["BULK"] and opts["include"] == ["JAX_全銘柄_ナイト"]
        assert opts["reuse_raw"] is False and opts["skip_fetched"] is False and opts["jax_enabled"] is True
        assert refetch.status()["plans"][0]["tries"] == 1

    def test_株探は種類で_ほかはモードごと(self):
        assert refetch.opts_for("kabutan_night", ["PTS夜_出来高"])["kabutan_items"] == ["PTS夜_出来高"]
        assert "include" not in refetch.opts_for("taisyaku", ["銘柄別残高一覧"])

    def test_更新されたら予定を終える(self):
        refetch.plan(_job("karauri"), [_f("karauri", "空売り_新規")], now=THU.replace(hour=18), is_business=BIZ, cfg={})
        j = _job("karauri")
        j._fetched_sheets = {("karauri", "空売り_新規")}
        refetch.plan(j, [], now=THU.replace(hour=18, minute=15), is_business=BIZ, cfg={})
        st = refetch.status()
        assert st["plans"] == [] and st["history"][0]["result"] == "更新されました"

    def test_回数の上限で終える(self):
        f = _f("jpx", "x", "いつもと違う", "行が大きく減りました")
        refetch.plan(_job("jpx"), [f], now=THU, is_business=BIZ, cfg={})
        for i in range(4):
            refetch.started("jpx", ["x"], THU)
        out = refetch.plan(_job("jpx"), [f], now=THU + timedelta(minutes=15), is_business=BIZ, cfg={})
        assert not out[0]["retry"] and "4回取り直しても" in out[0]["text"]
        assert refetch.status()["plans"] == []

    def test_締め切りを過ぎたら終える(self):
        refetch.plan(_job("tvscan"), [_f("tvscan")], now=THU.replace(hour=15, minute=0), is_business=BIZ, cfg={})
        assert refetch.expire(THU.replace(hour=16)) == ["tvscan|表"]
        assert refetch.status()["history"][0]["result"] == "締め切りまでに更新されませんでした"

    def test_アクセス制限ならその日はやめる(self):
        refetch.plan(_job("karauri"), [_f("karauri", "空売り_新規")], now=THU.replace(hour=18), is_business=BIZ, cfg={})
        refetch.finished(SimpleNamespace(state="blocked", note="アクセス制限（429）"), "karauri", ["空売り_新規"],
                         THU.replace(hour=18, minute=15))
        assert refetch.status()["plans"] == []
        out = refetch.plan(_job("karauri"), [_f("karauri", "空売り_新規")], now=THU.replace(hour=18, minute=30),
                           is_business=BIZ, cfg={})
        assert not out[0]["retry"] and out[0]["cause"] == "アクセス制限"

    def test_設定でオフ(self):
        out = refetch.plan(_job("karauri"), [_f("karauri")], now=THU.replace(hour=18), is_business=BIZ,
                           cfg={"refetch_enabled": False})
        assert not out[0]["retry"] and refetch.status()["plans"] == []
        assert refetch.tick(THU, lambda *a: pytest.fail("始めてはいけない"), {"refetch_enabled": False}) is None

    def test_ほかの取得が動いていれば始めない(self):
        refetch.plan(_job("karauri"), [_f("karauri")], now=THU.replace(hour=18), is_business=BIZ, cfg={})
        assert refetch.tick(THU.replace(hour=18, minute=30), lambda *a: None, {}) is None
        assert refetch.status()["plans"][0]["tries"] == 0

    def test_やめる(self):
        refetch.plan(_job("karauri"), [_f("karauri", "a"), _f("karauri", "b")], now=THU.replace(hour=18),
                     is_business=BIZ, cfg={})
        assert refetch.cancel("karauri|a") == 1 and len(refetch.status()["plans"]) == 1
        assert refetch.cancel() == 1 and refetch.status()["plans"] == []

    def test_同じ表は1つの予定にまとめる(self):
        for m in (0, 20):
            refetch.plan(_job("tdnet"), [_f("tdnet", "TDnet_20261224")], now=THU.replace(hour=9, minute=m),
                         is_business=BIZ, cfg={})
        assert len(refetch.status()["plans"]) == 1


# ── A/C 単体：エラーの説明と代替えのファイル（altfiles）──────────────────────────
class TestAlternatives:
    def test_サイト名はURLから(self):
        assert altfiles.site_of("https://kabutan.jp/warning/x") == "株探"
        assert altfiles.site_of("https://quote.jpx.co.jp/jpxhp/jcgi/wrap/qjsonp.aspx") == "JPX 株価検索"
        assert altfiles.site_of("", "taisyaku") == "日本証券金融"

    def test_前に取れていなければ取得一覧の列と代替え(self):
        d = altfiles.describe("kabutan_night", "PTS夜_値上がり率", "kabutan", "https://kabutan.jp/warning/x", "HTTP 500")
        assert d["site"] == "株探" and d["columns_from"] == "docs/取得一覧.md の列"
        assert d["columns"][:2] == ["証券コード", "銘柄名"] and "kabutan_PTS夜_値上がり率" in d["file"]
        firsts = [(a["mode"], a["curated"]) for a in d["alternatives"]]
        assert firsts[0][1] and {"pts", "jpts"} & {m for m, _c in firsts}

    def test_JPXクオート詳細の代替えはJPX株価情報(self):
        d = altfiles.describe("jquote_detail", "7203_現在値")
        assert d["alternatives"][0]["mode"] == "jpxquote" and d["alternatives"][0]["col_rate"] == 100

    def test_値の一致(self):
        a = pd.DataFrame([{"証券コード": "1301", "終値": "4,545", "出来高": 1000},
                          {"証券コード": "1332", "終値": "800", "出来高": 2000}])
        b = pd.DataFrame([{"銘柄コード": "1301", "現在値": 4545.0, "売買高": 1000},
                          {"銘柄コード": "1332", "現在値": 799.0, "売買高": 2000}])
        freshness.observe(_job("pts"), {"全銘柄": a}, now=THU)
        freshness.observe(_job("jpts"), {"Japannext_2026-12-24_相場情報_昼": b}, now=THU)
        alts = altfiles.alternatives("pts", "全銘柄", top=5)
        hit = [x for x in alts if x["mode"] == "jpts" and x["sheet"].endswith("相場情報_昼")][0]
        assert hit["value"]["codes"] == 2 and hit["value"]["values"] == 4
        assert hit["value"]["rate"] == 100            # 799 と 800 は 0.5% 以内
        assert "値の一致 100%" in hit["text"]

    def test_列が無ければ代替えも無い(self):
        assert altfiles.alternatives("nosuch", "x") == []
        d = altfiles.describe("nosuch", "x")
        assert d["alternatives"] == [] and "見つかりませんでした" in d["alt_text"]


# ── B/C 結合・総合：取得が終わったときのまとめ（run_job → report）───────────────
@pytest.fixture
def out(tmp_path, monkeypatch):
    import core.settings as settings_mod
    from core import bulk, exporter
    o = tmp_path / "output"
    (o / "raw").mkdir(parents=True)
    monkeypatch.setattr(settings_mod, "OUT_DIR", str(o))
    monkeypatch.setattr(exporter, "OUT_DIR", str(o))
    monkeypatch.setattr(bulk, "RAW_DIR", str(o / "raw"))
    monkeypatch.setattr(store, "DB_PATH", str(tmp_path / "db.sqlite"))
    store.init_db()
    return o


def _fake_mode(monkeypatch, mode, frames, fail=None):
    from core import bulk, manifest
    seq = iter(frames)

    def fetch(job):
        if fail:
            manifest.failed(fail, reason="HTTP 500", source="kabutan", url="https://kabutan.jp/warning/" + fail)
        return {k: v.copy() for k, v in next(seq).items()}
    monkeypatch.setitem(bulk.BULK, mode, fetch)


class TestRunReport:
    def test_2回目が同じなら_まとめに出る(self, out, monkeypatch):
        _fake_mode(monkeypatch, "kabutaiw", [{"表": _df()}, {"表": _df()}])
        for _ in range(2):
            job = jobs.create("kabutaiw", ["BULK"], {"export_format": "xlsx", "kabutaiw_enabled": True})
            runner.run_job(job)
        assert job.state == "done"
        st = job.report["stale"]
        assert len(st) == 1 and st[0]["kind"] == "中身が同じ" and st[0]["cause"] == "更新の時間が分からない"
        assert not st[0]["retry"] and job.snapshot()["report"] == job.report
        assert any("[まとめ] 更新されていない" in e["msg"] for e in job.logs)

    def test_エラーはファイル名・サイト・URL・列・代替え(self, out, monkeypatch):
        _fake_mode(monkeypatch, "kabutan_night", [{"PTS昼_値上がり率": _df()}], fail="PTS夜_値上がり率")
        job = jobs.create("kabutan_night", ["BULK"], {"export_format": "xlsx", "kabutan_enabled": True})
        runner.run_job(job)
        e = job.report["errors"][0]
        assert e["sheet"] == "PTS夜_値上がり率" and e["site"] == "株探"
        assert e["url"].startswith("https://kabutan.jp/") and e["reason"] == "HTTP 500"
        assert e["columns"] and e["alternatives"] and e["alternatives"][0]["curated"]
        rec = json.loads(sorted((out / "manifest").glob("*.json"))[-1].read_text(encoding="utf-8"))
        assert rec["schema"] == "extractor-manifest/1"          # 取得記録の形は変わらない
        assert "report" not in rec

    def test_一括では子の分を親に集める(self, out, monkeypatch):
        got = []

        def fake_run(child):
            child.state, child.rows = ("error", 0) if child.mode == "odx" else ("done", 1)
            child.freshness.append(_f(child.mode))
            got.append(child.mode)
        monkeypatch.setattr(runner, "run_job", fake_run)
        monkeypatch.setattr(runner, "export", lambda mode, payload, fmt="xlsx": f"/tmp/{mode}.xlsx")
        job = jobs.create("batch_list_evening", ["BULK"], {"batch_include": ["karauri", "odx"]})
        runner.run_batch(job, "xlsx")
        assert {f["mode"] for f in job.freshness} == {"karauri", "odx"}
        assert job._crashes and job._crashes[0]["mode"] == "odx"
        rep = runreport.build(job, None, now=THU.replace(hour=18))
        assert {s["mode"] for s in rep["stale"]} == {"karauri", "odx"}
        assert rep["errors"][0]["sheet"] == "（このモードの表すべて）" and rep["errors"][0]["mode"] == "odx"
        assert {p["mode"] for p in rep["refetch"]} == {"karauri", "odx"}

    def test_URLの秘密は伏せる(self, out):
        job = jobs.create("edinet", ["BULK"], {"edinet_api_key": "SECRETKEY123"})
        rec = {"results": [{"outcome": "失敗", "sheet": "EDINET_書類一覧", "mode": "edinet", "source": "edinet",
                            "url": "https://api.edinet-fsa.go.jp/x?Subscription-Key=SECRETKEY123", "reason": "HTTP 401"}]}
        rep = runreport.build(job, rec)
        assert "SECRETKEY123" not in json.dumps(rep, ensure_ascii=False)


# ── B 結合：画面の口（API・ページ）───────────────────────────────────────────
def test_取り直しのAPI(monkeypatch):
    import app as A
    refetch.plan(_job("karauri"), [_f("karauri", "空売り_新規")], now=datetime.now().replace(hour=18, minute=0),
                 is_business=lambda d: True, cfg={})
    c = A.app.test_client()
    d = c.get("/api/refetch").get_json()
    assert d["enabled"] is True and d["interval_min"] == 15
    r = c.post("/api/refetch/cancel", json={"key": "karauri|空売り_新規"}).get_json()
    assert r["cancelled"] == 1 and r["plans"] == []


def test_取れなかった項目のページに列と代替え(out, monkeypatch):
    import app as A
    (out / "manifest").mkdir()
    (out / "manifest" / "20261224_100000_kabutan_night.json").write_text(json.dumps({
        "schema": "extractor-manifest/1", "mode": "kabutan_night", "started_at": datetime.now().isoformat(timespec="seconds"),
        "files": [], "results": [{"sheet": "PTS夜_値上がり率", "outcome": "失敗", "source": "kabutan",
                                  "url": "javascript:alert(1)", "reason": "HTTP 500", "mode": "kabutan_night"}]},
        ensure_ascii=False), encoding="utf-8")
    from core import fetchresults
    monkeypatch.setattr(fetchresults, "_manifest_dir", lambda: str(out / "manifest"))
    html = A.app.test_client().get("/fetch-results").get_data(as_text=True)
    assert "代替えのファイル" in html and "株探" in html and "列の一致" in html
    assert "取り直しの予定" in html
    d = A.app.test_client().get("/api/fetch-results").get_json()
    row = d["current"][0]
    assert row["サイト名"] == "株探" and row["代替え"] and row["列"]
