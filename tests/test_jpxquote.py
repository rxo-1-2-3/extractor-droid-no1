"""JPX株価情報（quote.jpx.co.jp の公式JSON）の取得・解析を固定する。

実機のネットワーク記録から取得した本物の応答JSONを tests/fixtures に置き、
それを使って検査する。合成データだと「想像どおりに作った資料を自分で解析して
通っただけ」になるため。

なお本モードは fetch_public_url（SSRF対策でグローバルIP宛のみ許可）を通るので、
ローカルの模擬サーバ(127.0.0.1)では試せない。ここでは fetch_public_url を
差し替えて、送信先と解析結果を固定する。
"""

import json
import threading
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

from core import bulk, chunk, jpxquote, manifest

FIXTURE = (Path(__file__).parent / "fixtures" / "jpx_quote_1301.json").read_text(encoding="utf-8")


def make_job(tickers, **opts):
    logs = []
    return SimpleNamespace(
        tickers=list(tickers),
        opts={"sleep_min": 0.0, **opts},
        stop_flag=threading.Event(),
        log=lambda level, msg: logs.append((level, msg)),
        logs=logs, total=0, done=0, rows=0, current="",
    )


def run(tickers, body=None, notice=None, sleeps=None, **opts):
    """モードを1回動かして (シート, ジョブ, 株価JSONのURL一覧) を返す。

    実行の最初に1回だけ入る「お知らせ」のリクエストは calls から外して返す。
    待ち時間は潰す（間隔を守っているかは TestThrottle で別に見る）。
    """
    raw = (body if body is not None else FIXTURE).encode("utf-8")
    alert = (notice if notice is not None else '{"status":0,"message":""}').encode("utf-8")
    calls = []

    def fake_fetch(url, timeout=30, max_hops=4, headers=None):
        calls.append((url, dict(headers or {})))
        return alert if "alertmessage.aspx" in url else raw

    with patch.object(bulk, "fetch_public_url", fake_fetch), \
         patch.object(bulk, "_save_raw", lambda *a, **k: ""), \
         patch("time.sleep", lambda s: (sleeps.append(s) if sleeps is not None else None)):
        job = make_job(tickers, **opts)
        sheets = jpxquote.fetch_jpxquote(job)
    return sheets, job, [c for c in calls if "qjsonp.aspx" in c[0]]


class TestNotice(unittest.TestCase):
    """お知らせのエンドポイント。銘柄データは入っておらず status と message だけ。"""

    def _all_calls(self, tickers, notice):
        calls = []

        def fake_fetch(url, timeout=30, max_hops=4, headers=None):
            calls.append(url)
            return (notice if "alertmessage.aspx" in url else FIXTURE).encode("utf-8")

        with patch.object(bulk, "fetch_public_url", fake_fetch), \
             patch.object(bulk, "_save_raw", lambda *a, **k: ""), \
             patch("time.sleep", lambda s: None):
            job = make_job(tickers)
            jpxquote.fetch_jpxquote(job)
        return calls, job

    def test_checked_once_not_per_ticker(self):
        """銘柄ごとには叩かない。データが入っていないので回数を増やす意味がない。"""
        calls, _job = self._all_calls(["1301", "7203", "6758"], '{"status":0,"message":""}')
        self.assertEqual(sum(1 for u in calls if "alertmessage.aspx" in u), 1)
        self.assertEqual(sum(1 for u in calls if "qjsonp.aspx" in u), 3)

    def test_checked_before_fetching(self):
        calls, _job = self._all_calls(["1301"], '{"status":0,"message":""}')
        self.assertIn("alertmessage.aspx", calls[0])

    def test_empty_message_is_not_logged(self):
        _calls, job = self._all_calls(["1301"], '{"status":0,"message":""}')
        self.assertFalse(any("お知らせ" in m for _l, m in job.logs))

    def test_message_is_surfaced(self):
        """配信停止や遅延の本文が入ったら必ずログに出す。値が空で返る理由になる。"""
        _calls, job = self._all_calls(
            ["1301"], '{"status":0,"message":"相場情報の配信を停止しています"}')
        self.assertTrue(any("相場情報の配信を停止しています" in m for _l, m in job.logs))

    def test_failure_does_not_stop_the_run(self):
        """お知らせが読めないことは株価が取れないことではない。"""
        def fake_fetch(url, timeout=30, max_hops=4, headers=None):
            if "alertmessage.aspx" in url:
                raise OSError("timeout")
            return FIXTURE.encode("utf-8")

        with patch.object(bulk, "fetch_public_url", fake_fetch), \
             patch.object(bulk, "_save_raw", lambda *a, **k: ""), \
             patch("time.sleep", lambda s: None):
            job = make_job(["1301"])
            sheets = jpxquote.fetch_jpxquote(job)
        self.assertEqual(len(sheets["JPX株価_現在値"]), 1)


class TestThrottle(unittest.TestCase):
    """理念1：ホスト別1.5秒以上の間隔を空ける。"""

    def test_waits_at_least_the_gate(self):
        sleeps = []
        run(["1301", "7203"], sleeps=sleeps, sleep_min=0.0)
        self.assertTrue(sleeps)
        self.assertTrue(all(s >= 1.5 for s in sleeps), sleeps)


class TestRequest(unittest.TestCase):
    """送信先を固定する。HTMLページではなくJSONのエンドポイントを叩くこと。"""

    def test_one_request_per_ticker(self):
        _s, _j, calls = run(["1301", "7203"])
        self.assertEqual(len(calls), 2)

    def test_url_shape(self):
        _s, _j, calls = run(["1301"])
        url = calls[0][0]
        self.assertIn("quote.jpx.co.jp/jpxhp/jcgi/wrap/qjsonp.aspx", url)
        self.assertIn("F=ctl/stock_detail", url)
        self.assertTrue(url.endswith("qcode=1301"))

    def test_not_the_html_page(self):
        """index.aspx のHTMLは空の器なので、そこを叩いてはいけない。"""
        _s, _j, calls = run(["1301"])
        self.assertNotIn("index.aspx", calls[0][0])

    def test_duplicates_fetched_once(self):
        """1301 / 1301.T / 13010 は同じ銘柄。二度取らない（理念4）。"""
        _s, _j, calls = run(["1301", "1301.T", "13010", "7203"])
        self.assertEqual([u for u, _h in calls],
                         ["https://quote.jpx.co.jp/jpxhp/jcgi/wrap/qjsonp.aspx"
                          "?F=ctl/stock_detail&qcode=1301",
                          "https://quote.jpx.co.jp/jpxhp/jcgi/wrap/qjsonp.aspx"
                          "?F=ctl/stock_detail&qcode=7203"])

    def test_max_tickers(self):
        _s, _j, calls = run(["1301", "7203", "6758"], max_tickers=2)
        self.assertEqual(len(calls), 2)


class TestQuoteSheet(unittest.TestCase):
    """現在値シートの値を実機の応答で固定する。"""

    @classmethod
    def setUpClass(cls):
        sheets, _j, _c = run(["1301"])
        cls.row = sheets["JPX株価_現在値"].iloc[0]

    def test_identity(self):
        self.assertEqual(self.row["証券コード"], "1301")
        self.assertEqual(self.row["銘柄名"], "極洋")        # NAME は全角空白入りなので FLLN を使う
        self.assertEqual(self.row["ISINコード"], "JP3257200000")
        self.assertEqual(self.row["市場区分"], "プライム")   # LISS は半角カナ(ﾌﾟﾗｲﾑ)
        self.assertEqual(self.row["業種"], "水産・農林業")
        self.assertEqual(self.row["売買単位"], "100")

    def test_prices(self):
        self.assertEqual(self.row["日付"], "2026/12/07")
        self.assertEqual(self.row["現在値"], "4,545")
        self.assertEqual(self.row["始値"], "4,545")
        self.assertEqual(self.row["高値"], "4,560")
        self.assertEqual(self.row["安値"], "4,510")
        self.assertEqual(self.row["前日終値"], "4,530")
        self.assertEqual(self.row["前日比"], "+15")

    def test_volume_and_cap(self):
        self.assertEqual(self.row["売買高"], "20,500")
        self.assertEqual(self.row["売買代金"], "93,099,500")
        self.assertEqual(self.row["時価総額"], "54,714,621,990.0")
        self.assertEqual(self.row["発行済株式数"], "12,078,283")

    def test_year_range(self):
        self.assertEqual(self.row["年初来高値"], "5,450")
        self.assertEqual(self.row["年初来高値日"], "2026/02/27")
        self.assertEqual(self.row["年初来安値"], "4,165")
        self.assertEqual(self.row["年初来安値日"], "2026/06/04")


class TestHistorySheet(unittest.TestCase):
    """日足（A_HISTDAYL）の分解を固定する。"""

    @classmethod
    def setUpClass(cls):
        sheets, _j, _c = run(["1301"])
        cls.df = sheets["JPX株価_日足"]

    def test_row_count(self):
        self.assertEqual(len(self.df), 360)

    def test_first_row(self):
        r = self.df.iloc[0]
        self.assertEqual(r["日付"], "2025/06/13")
        self.assertEqual((r["始値"], r["高値"], r["安値"], r["終値"]),
                         ("4570.0", "4595.0", "4510.0", "4545.0"))
        self.assertEqual(r["売買高"], "38400")

    def test_margin_columns_are_shares_and_yen_pairs(self):
        """列7×終値≒列9、列8×終値≒列10。この対応が崩れたら列の意味が変わった合図。

        信用売残/買残という割り当て自体は大小関係からの推定で、実機では未確認。
        """
        checked = 0
        for _i, r in self.df.iterrows():
            if r["信用売残"] and r["信用売残金額"]:
                est = float(r["信用売残"]) * float(r["終値"])
                self.assertLess(abs(est - float(r["信用売残金額"])) / float(r["信用売残金額"]), 0.15)
                checked += 1
            if r["信用買残"] and r["信用買残金額"]:
                est = float(r["信用買残"]) * float(r["終値"])
                self.assertLess(abs(est - float(r["信用買残金額"])) / float(r["信用買残金額"]), 0.15)
        self.assertEqual(checked, 47)

    def test_extra_columns_are_not_dropped(self):
        """列が増えても捨てない。黙って落とすと気づけない。"""
        rows = jpxquote._history_rows("1301", "2026/12/04,1,2,3,4,5,,,,,,99,100")
        self.assertEqual(rows[0]["列12"], "99")
        self.assertEqual(rows[0]["列13"], "100")

    def test_short_rows_are_kept(self):
        rows = jpxquote._history_rows("1301", "2026/12/04,1,2,3,4,5")
        self.assertEqual(rows[0]["終値"], "4")
        self.assertEqual(rows[0]["信用売残"], "")


class TestIndexSheet(unittest.TestCase):
    """投資指標（INDEX_INFOMATION）を固定する。"""

    @classmethod
    def setUpClass(cls):
        sheets, _j, _c = run(["1301"])
        cls.df = sheets["JPX株価_投資指標"]

    def test_rows(self):
        self.assertEqual(len(self.df), 4)
        self.assertEqual(list(self.df["連単種別"]), ["連結", "単体", "中連", "中間"])

    def test_consolidated_values(self):
        r = self.df.iloc[0]
        self.assertEqual(r["決算期"], "2026/03")
        self.assertEqual(r["EPS"], "576.02")
        self.assertEqual(r["1株当たり純資産"], "6,511.31")
        self.assertEqual(r["ROE"], "9.5")
        self.assertEqual(r["PER"], "7.86")
        self.assertEqual(r["PBR"], "0.70")

    def test_dividend_on_unconsolidated_row(self):
        self.assertEqual(self.df.iloc[1]["年間配当金"], "150.00")


class TestOddResponses(unittest.TestCase):
    """応答が想定と違うときに、黙って空を返さないこと。"""

    def test_jsonp_wrapper_is_tolerated(self):
        """エンドポイント名は qjsonp。callback(...) で包まれても読めること。"""
        sheets, _j, _c = run(["1301"], body="cb(" + FIXTURE + ");")
        self.assertEqual(len(sheets["JPX株価_現在値"]), 1)

    def test_no_hit_is_reported(self):
        body = json.dumps({"section1": {"data": {}, "hitcount": 0, "status": 0},
                           "status": 0, "ver": "2.0.0"})
        sheets, job, _c = run(["9999"], body=body)
        self.assertIn("JPX株価情報", sheets)
        self.assertIn("取得なし", str(sheets["JPX株価情報"].iloc[0, 0]))
        self.assertTrue(any("該当データなし" in m for _l, m in job.logs))

    def test_no_hit_saves_raw(self):
        """該当なしでも生JSONを残す（理念3）。何が返ったか後から追えるように。"""
        body = json.dumps({"section1": {"data": {}, "hitcount": 0, "status": 0}, "status": 0})
        saved = []
        with patch.object(bulk, "fetch_public_url",
                          lambda *a, **k: body.encode()), \
             patch.object(bulk, "_save_raw",
                          lambda source, *a, **k: saved.append(source) or ""):
            jpxquote.fetch_jpxquote(make_job(["9999"]))
        self.assertIn("JPX株価_該当なし", saved)

    def test_no_tickers_returns_error(self):
        with patch.object(bulk, "fetch_public_url", lambda *a, **k: b"{}"):
            result = jpxquote.fetch_jpxquote(make_job([]))
        self.assertIn("エラー", result)

    def test_access_limit_stops(self):
        """429/403 は RuntimeError で上がってくる。即停止する。"""
        def boom(*a, **k):
            raise RuntimeError("HTTP 429")
        with patch.object(bulk, "fetch_public_url", boom), \
             patch.object(bulk, "_save_raw", lambda *a, **k: ""):
            job = make_job(["1301", "7203", "6758"])
            jpxquote.fetch_jpxquote(job)
        self.assertTrue(any("で停止" in m for _l, m in job.logs))
        self.assertLessEqual(job.done, 1)


class TestNoneStreak(unittest.TestCase):
    """断りも「該当なし」の形で返る。続いたら止め、次回にやり直せるようにする（KI-04）。"""

    NONE = json.dumps({"section1": {"data": {}, "hitcount": 0, "status": 0}, "status": 0})

    def _run(self, tickers, none_codes):
        """none_codes の銘柄だけ該当なしを返す。(シート, ジョブ, 取りに行った数, 済みにした銘柄, 失敗の記録)"""
        calls, done, failed = [], [], []

        def fake_fetch(url, timeout=30, max_hops=4, headers=None):
            if "alertmessage.aspx" in url:
                return b'{"status":0,"message":""}'
            code = url.split("qcode=")[1][:4]
            calls.append(code)
            return (self.NONE if code in none_codes else FIXTURE).encode("utf-8")

        real_done = chunk.Splitter.done
        with patch.object(bulk, "fetch_public_url", fake_fetch), \
             patch.object(bulk, "_save_raw", lambda *a, **k: ""), \
             patch.object(chunk.Splitter, "done",
                          lambda sp, code, buffers=None: done.append(code) or real_done(sp, code, buffers)), \
             patch.object(manifest, "failed", lambda sheet, **k: failed.append(sheet)), \
             patch("time.sleep", lambda s: None):
            job = make_job(tickers, resume_enabled=False)
            sheets = jpxquote.fetch_jpxquote(job)
        return sheets, job, calls, done, failed

    def test_最初から断られたら20銘柄で止める(self):
        codes = [str(c) for c in range(1301, 1401)]
        _s, job, calls, done, failed = self._run(codes, set(codes))
        self.assertEqual(len(calls), 20)
        self.assertEqual(done, [])                       # 次回にやり直せる
        self.assertIn("JPX株価_連続該当なし", failed)
        self.assertTrue(any(lv == "error" and "続けて該当なし" in m for lv, m in job.logs))

    def test_途中から断られても止まり取れた分は残る(self):
        codes = [str(c) for c in range(1301, 1401)]
        sheets, _j, calls, done, _f = self._run(codes, set(codes[30:]))
        self.assertEqual(len(calls), 50)
        self.assertEqual(done, codes[:30])
        self.assertEqual(len(sheets["JPX株価_現在値"]), 30)

    def test_ばらばらの該当なしでは止まらない(self):
        codes = [str(c) for c in range(1301, 1361)]
        none = set(codes[5:24]) | set(codes[40:59])      # 19銘柄ずつ
        sheets, _j, calls, done, failed = self._run(codes, none)
        self.assertEqual(len(calls), 60)
        self.assertEqual(sorted(done), codes)
        self.assertEqual(len(sheets["JPX株価_現在値"]), 22)
        self.assertNotIn("JPX株価_連続該当なし", failed)

    def test_最後が該当なしで終わっても済みにする(self):
        _s, _j, _c, done, _f = self._run(["1301", "1302", "1303"], {"1302", "1303"})
        self.assertEqual(done, ["1301", "1302", "1303"])


class TestDateFilter(unittest.TestCase):
    """日足の日付の絞り込み。本物の応答（1301・2025/06/13〜2026/12/04の360行）で見る。"""

    def test_default_is_all_dates(self):
        sheets, _j, _c = run(["1301"])
        self.assertEqual(len(sheets["JPX株価_日足"]), 360)

    def test_latest_keeps_only_newest_day(self):
        sheets, job, calls = run(["1301"], jpxquote_range="latest")
        df = sheets["JPX株価_日足"]
        self.assertEqual(len(df), 1)
        self.assertEqual(df.iloc[0]["日付"], "2026/12/04")
        self.assertEqual(len(calls), 1)          # 絞ってもリクエスト数は変わらない
        self.assertEqual(len(sheets["JPX株価_現在値"]), 1)

    def test_range_both_ends(self):
        sheets, _j, _c = run(["1301"], jpxquote_range="range",
                             jpxquote_from="2026-11-04", jpxquote_to="2026-11-10")
        got = list(sheets["JPX株価_日足"]["日付"])
        self.assertEqual(got, ["2026/11/04", "2026/11/05", "2026/11/06",
                               "2026/11/09", "2026/11/10"])   # 11/07・08は土日で営業日なし

    def test_range_single_day(self):
        sheets, _j, _c = run(["1301"], jpxquote_range="range",
                             jpxquote_from="2026-12-04", jpxquote_to="2026-12-04")
        self.assertEqual(list(sheets["JPX株価_日足"]["日付"]), ["2026/12/04"])

    def test_range_open_ended(self):
        sheets, _j, _c = run(["1301"], jpxquote_range="range", jpxquote_from="2026-12-01")
        self.assertEqual(list(sheets["JPX株価_日足"]["日付"]),
                         ["2026/12/01", "2026/12/02", "2026/12/03", "2026/12/04"])
        sheets, _j, _c = run(["1301"], jpxquote_range="range", jpxquote_to="2025-06-16")
        self.assertEqual(list(sheets["JPX株価_日足"]["日付"]),
                         ["2025/06/13", "2025/06/16"])

    def test_reversed_ends_are_swapped(self):
        """開始と終了が逆でも0行にしない。打ち間違いで空の表を渡すのは不親切。"""
        sheets, _j, _c = run(["1301"], jpxquote_range="range",
                             jpxquote_from="2026-11-10", jpxquote_to="2026-11-04")
        self.assertEqual(len(sheets["JPX株価_日足"]), 5)

    def test_range_without_dates_falls_back_to_all(self):
        sheets, job, _c = run(["1301"], jpxquote_range="range")
        self.assertEqual(len(sheets["JPX株価_日足"]), 360)
        self.assertTrue(any("空欄" in m for _l, m in job.logs))

    def test_period_panel_dates_are_used_when_mode_fields_empty(self):
        """画面の「取得期間」に入っている日付も拾う。"""
        sheets, _j, _c = run(["1301"], jpxquote_range="range",
                             start_date="2026-12-03", end_date="2026-12-04")
        self.assertEqual(list(sheets["JPX株価_日足"]["日付"]), ["2026/12/03", "2026/12/04"])

    def test_no_match_warns_with_available_span(self):
        """指定日に無ければ、取れる範囲をログで知らせる。黙って0行にしない。"""
        sheets, job, _c = run(["1301"], jpxquote_range="range",
                              jpxquote_from="2020-01-01", jpxquote_to="2020-01-31")
        self.assertNotIn("JPX株価_日足", sheets)
        self.assertIn("JPX株価_現在値", sheets)        # 現在値は絞り込みの対象外
        self.assertTrue(any("2025/06/13" in m and "2026/12/04" in m for _l, m in job.logs))

    def test_available_span_is_logged(self):
        _s, job, _c = run(["1301"])
        self.assertTrue(any("取得できた日付の幅" in m and "2025/06/13" in m
                            for _l, m in job.logs))

    def test_unknown_range_value_is_treated_as_all(self):
        sheets, _j, _c = run(["1301"], jpxquote_range="でたらめ")
        self.assertEqual(len(sheets["JPX株価_日足"]), 360)

    def test_rows_without_a_date_are_kept(self):
        """日付が読めない行は絞り込みで落とさない。"""
        rows = [{"日付": "2026/12/04"}, {"日付": ""}, {"日付": "2026/11/04"}]
        kept = jpxquote._filter_history(rows, "range", "20261201", "")
        self.assertEqual(len(kept), 2)
        self.assertEqual(kept[1]["日付"], "")

    def test_canon_date(self):
        for raw, want in (("2026/12/04", "20261204"), ("2026-12-04", "20261204"),
                          ("20261204", "20261204"), ("2026/1/4", "20260104"),
                          ("", ""), ("—", ""), ("12/04", "")):
            self.assertEqual(jpxquote._canon_date(raw), want)

    def test_resolve_range(self):
        self.assertEqual(jpxquote._resolve_range({}), ("all", "", ""))
        self.assertEqual(jpxquote._resolve_range({"jpxquote_range": "latest",
                                                  "jpxquote_from": "2026-01-01"}),
                         ("latest", "", ""))      # latest は日付を使わない


class TestMarketFallback(unittest.TestCase):
    """市場区分が空のときに生の LISS で埋める。ETFは LISS_CNV が空で返る。"""

    def test_real_stock_uses_converted_field(self):
        sheets, _j, _c = run(["1301"])
        self.assertEqual(sheets["JPX株価_現在値"].iloc[0]["市場区分"], "プライム")

    def test_halfwidth_kana_is_widened(self):
        row = {"市場区分": ""}
        jpxquote._fill_market(row, {"LISS": "ｽﾀﾝﾀﾞｰﾄﾞ"})
        self.assertEqual(row["市場区分"], "スタンダード")

    def test_existing_value_is_kept(self):
        row = {"市場区分": "グロース"}
        jpxquote._fill_market(row, {"LISS": "別の値"})
        self.assertEqual(row["市場区分"], "グロース")

    def test_both_empty_stays_empty(self):
        row = {"市場区分": ""}
        jpxquote._fill_market(row, {})
        self.assertEqual(row["市場区分"], "")      # 無いものは作らない


class TestCodeNormalize(unittest.TestCase):
    def test_canon(self):
        for raw, want in (("1301", "1301"), ("1301.T", "1301"), ("13010", "1301"),
                          ("130A", "130A"), ("130A0", "130A"), (" 1301 ", "1301")):
            self.assertEqual(jpxquote._canon_code(raw), want)


if __name__ == "__main__":
    unittest.main()
