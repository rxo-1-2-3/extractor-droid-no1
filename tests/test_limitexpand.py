# -*- coding: utf-8 -*-
"""制限値幅の拡大（2営業日連続の判定）。

東証の公式ルールと、実際に出たマーケットニュースの数値で検算する。
ここが間違うとストップ値段そのものがずれるので、計算は実例に当てて確かめる。
"""

import os
from datetime import date

import pandas as pd
import pytest

from core import limitexpand as L


# 2026-12 … 7(月) 8(火) 9(水) 10(木) 11(金) 12(土) 13(日) 14(月)
def biz(d):
    return d.weekday() < 5


def frame(rows):
    return pd.DataFrame(rows)


class TestSide:
    def test_種別から側を決める(self):
        # JPXのページに明記：1:ストップ高 2:ストップ安 3:ストップ高気配 4:ストップ安気配
        assert L.side_of("1") == "up"
        assert L.side_of("3") == "up"
        assert L.side_of("2") == "down"
        assert L.side_of("4") == "down"

    def test_余計な文字が付いていても読む(self):
        assert L.side_of("種別2") == "down"
        assert L.side_of(" 1 ") == "up"
        assert L.side_of(1) == "up"

    def test_読めない種別はNone(self):
        for v in ("", None, "x", "9", "0"):
            assert L.side_of(v) is None


class TestExpandedAgainstOfficialNotices:
    """東証マーケットニュースの実例と突き合わせる。

    拡大は「該当した側だけ・通常の4倍」。反対側は通常のままであることを、
    公表された数値で確かめる。
    """

    # (基準値段, 側, 通常の値幅, 拡大後の値幅, 出典の日付とコード)
    CASES = [
        (751, "up", 150, 600, "2026/09/29 4178"),
        (2041, "up", 500, 2000, "2026/09/29 7133"),
        (2027, "up", 500, 2000, "2026/03/17 3441"),
        (5023, "up", 1000, 4000, "2025/12/05 4516"),
        (5269, "down", 1000, 4000, "2026/11/09 2914"),
        (473, "up", 80, 320, "2025/11/04 6276"),
        (2077, "up", 500, 2000, "2025/11/04 3655"),
        (1100, "up", 300, 1200, "2025/12/29 7116"),
        (714, "up", 150, 600, "2025/12/29 3541"),
        (2134, "up", 500, 2000, "2021/09/07 9919"),
        (2696, "up", 500, 2000, "2024/01/23 5127"),
        (2584, "up", 500, 2000, "2024/01/23 9249"),
        (1008, "up", 300, 1200, "2025/09/05 9425"),
    ]

    @pytest.mark.parametrize("base,side,normal,wide,src", CASES)
    def test_通常の値幅が公表値と合う(self, base, side, normal, wide, src):
        got = L.expanded(base, side)
        assert got["通常の制限値幅"] == normal, src

    @pytest.mark.parametrize("base,side,normal,wide,src", CASES)
    def test_拡大後が通常の4倍(self, base, side, normal, wide, src):
        got = L.expanded(base, side)
        assert got["拡大後の制限値幅"] == wide, src
        assert got["拡大後の制限値幅"] == normal * L.EXPAND_FACTOR

    @pytest.mark.parametrize("base,side,normal,wide,src", CASES)
    def test_反対側は通常のまま(self, base, side, normal, wide, src):
        got = L.expanded(base, side)
        if side == "up":
            # 下限は通常どおり ＝ ストップ安 = 基準値段 - 通常の値幅
            assert got["ストップ安"] == base - normal, src
        else:
            assert got["ストップ高"] == base + normal, src

    def test_該当した側が広がる(self):
        up = L.expanded(2027, "up")
        assert up["ストップ高"] - 2027 == 2000       # 上側が4倍
        assert 2027 - up["ストップ安"] == 500        # 下側は通常
        down = L.expanded(5269, "down")
        assert 5269 - down["ストップ安"] == 4000
        assert down["ストップ高"] - 5269 == 1000

    def test_ストップ安は0円を下回らない(self):
        from core.pricerange import STOP_LOW_FLOOR
        # 4倍に広げると値がさ株では下限が0を割る。既存の price_range と
        # 同じ最小呼値で止める（0ちょうどだと「タダで買える」表示になる）
        for base in (20, 2000, 20000, 100000):
            got = L.expanded(base, "down")["ストップ安"]
            assert got >= STOP_LOW_FLOOR, base
        assert L.expanded(20000, "down")["ストップ安"] == STOP_LOW_FLOOR

    def test_読めない値段はNone(self):
        assert L.expanded(None, "up") is None
        assert L.expanded("やすい", "up") is None


class TestReadDay:
    def test_コードと種別を読む(self):
        df = frame([{"コード": "3441", "種別": "1"}, {"コード": "2914", "種別": "4"}])
        got = L.read_day(df)
        assert got == {"3441": {"up"}, "2914": {"down"}}

    def test_列名が違っても読む(self):
        df = frame([{"銘柄コード": "1301", "ストップ情報の種別": "2"}])
        assert L.read_day(df) == {"1301": {"down"}}

    def test_種別の列が無ければ側を決めつけない(self):
        # 勝手に上側と決めると予想値がずれる。判定から外すための印を入れる。
        df = frame([{"コード": "1301"}])
        assert L.read_day(df) == {"1301": {"?"}}

    def test_同じ銘柄が両側に出ることもある(self):
        df = frame([{"コード": "1301", "種別": "1"}, {"コード": "1301", "種別": "2"}])
        assert L.read_day(df) == {"1301": {"up", "down"}}

    def test_コード列が無ければ空(self):
        assert L.read_day(frame([{"名前": "あ"}])) == {}

    def test_空の表でも落ちない(self):
        assert L.read_day(None) == {}
        assert L.read_day(pd.DataFrame()) == {}

    def test_コードを正規化する(self):
        df = frame([{"コード": "13010", "種別": "1"}])
        assert list(L.read_day(df)) == ["1301"]


class TestStreaks:
    def test_連続した営業日を数える(self):
        hist = {date(2026, 12, 8): {"1301": {"up"}},
                date(2026, 12, 9): {"1301": {"up"}},
                date(2026, 12, 10): {"1301": {"up"}}}
        got = L.streaks(hist, biz)
        assert got[date(2026, 12, 8)][("1301", "up")] == 1
        assert got[date(2026, 12, 9)][("1301", "up")] == 2
        assert got[date(2026, 12, 10)][("1301", "up")] == 3

    def test_間があくと1に戻る(self):
        hist = {date(2026, 12, 8): {"1301": {"up"}},
                date(2026, 12, 10): {"1301": {"up"}}}      # 9日が抜けている
        got = L.streaks(hist, biz)
        assert got[date(2026, 12, 10)][("1301", "up")] == 1

    def test_土日をまたいでも連続とみなす(self):
        # 金(11日)と月(14日)は営業日として連続
        hist = {date(2026, 12, 11): {"1301": {"up"}},
                date(2026, 12, 14): {"1301": {"up"}}}
        got = L.streaks(hist, biz)
        assert got[date(2026, 12, 14)][("1301", "up")] == 2

    def test_側が変われば別に数える(self):
        hist = {date(2026, 12, 9): {"1301": {"up"}},
                date(2026, 12, 10): {"1301": {"down"}}}
        got = L.streaks(hist, biz)
        assert got[date(2026, 12, 10)].get(("1301", "up")) is None
        assert got[date(2026, 12, 10)][("1301", "down")] == 1

    def test_側が分からない行は数えない(self):
        hist = {date(2026, 12, 9): {"1301": {"?"}},
                date(2026, 12, 10): {"1301": {"?"}}}
        assert L.streaks(hist, biz)[date(2026, 12, 10)] == {}

    def test_営業日判定が無くても動く(self):
        hist = {date(2026, 12, 9): {"1301": {"up"}},
                date(2026, 12, 10): {"1301": {"up"}}}
        got = L.streaks(hist, None)
        assert got[date(2026, 12, 10)][("1301", "up")] == 2


class TestJudge:
    """保存済みの原本を差し替えて、判定の筋道を確かめる。"""

    @pytest.fixture
    def raws(self, tmp_path, monkeypatch):
        monkeypatch.setattr(L, "RAW_DIR", str(tmp_path))
        def put(day, stem, rows):
            folder = tmp_path / day
            folder.mkdir(exist_ok=True)
            pd.DataFrame(rows).to_csv(folder / f"{stem}.csv", index=False,
                                      encoding="cp932")
        return put

    def test_2営業日連続なら内国株は拡大(self, raws):
        raws("2026-12-09", L.STOCK_STEM, [{"コード": "3441", "種別": "1"}])
        raws("2026-12-10", L.STOCK_STEM, [{"コード": "3441", "種別": "1"}])
        stock, etf, notes = L.judge(is_business=biz, closes={"3441": 2027})
        assert len(stock) == 1
        assert stock[0]["証券コード"] == "3441"
        assert stock[0]["連続した営業日数"] == 2
        assert stock[0]["拡大後の制限値幅"] == 2000
        assert stock[0]["ストップ安"] == 1527        # 下限は通常どおり

    def test_1日だけなら内国株は拡大しない(self, raws):
        raws("2026-12-10", L.STOCK_STEM, [{"コード": "3441", "種別": "1"}])
        stock, etf, _ = L.judge(is_business=biz)
        assert stock == []

    def test_ETFは1営業日で拡大(self, raws):
        # ETF・ETN・レバレッジ商品は内国株より条件がゆるい（JPXのページに明記）
        raws("2026-12-10", L.ETF_STEM, [{"コード": "1570", "種別": "2"}])
        stock, etf, _ = L.judge(is_business=biz, closes={"1570": 20000})
        assert len(etf) == 1
        assert etf[0]["連続した営業日数"] == 1
        assert etf[0]["拡大の条件"] == "1営業日連続"
        assert "下限" in etf[0]["該当した側"]

    def test_終値が無ければ値段は出さない(self, raws):
        raws("2026-12-09", L.STOCK_STEM, [{"コード": "3441", "種別": "1"}])
        raws("2026-12-10", L.STOCK_STEM, [{"コード": "3441", "種別": "1"}])
        stock, _, _ = L.judge(is_business=biz)
        assert "未計算" in str(stock[0]["基準値段"])
        assert "ストップ高" not in stock[0]          # 当て推量で埋めない

    def test_原本が無ければ覚書で知らせる(self, raws):
        stock, etf, notes = L.judge(is_business=biz)
        assert stock == [] and etf == []
        assert any("見つかりません" in n for n in notes)

    def test_側が違えば連続にしない(self, raws):
        raws("2026-12-09", L.STOCK_STEM, [{"コード": "3441", "種別": "1"}])
        raws("2026-12-10", L.STOCK_STEM, [{"コード": "3441", "種別": "2"}])
        stock, _, _ = L.judge(is_business=biz, closes={"3441": 2027})
        assert stock == []

    def test_外国銘柄と戻りの注意を必ず添える(self, raws):
        # 2026-12-10 に戻りの判定を実装した。四本値があれば判定し、
        # 無ければ「判定していない」と書く。どちらかは必ず注記する。
        raws("2026-12-10", L.STOCK_STEM, [{"コード": "3441", "種別": "1"}])
        _, _, notes = L.judge(is_business=biz)
        assert any("重複上場外国銘柄" in n for n in notes)
        assert any("判定していません" in n for n in notes), "四本値が無い旨の注記が無い"
        _, _, n2 = L.judge(is_business=biz, bars={"3441": []})
        assert any("通常に戻る日は" in x for x in n2) or any("判定していません" in x for x in n2)

    def test_呼値の丸めについて注記する(self, raws):
        # 2026-12-10 に丸めを実装した。区分表があれば丸め、無ければ丸めない。
        # どちらなのか読み手に分かるよう、必ずどちらかを注記する。
        raws("2026-12-10", L.STOCK_STEM, [{"コード": "3441", "種別": "1"}])
        _, _, notes = L.judge(is_business=biz)
        assert any("丸めていません" in n for n in notes), "丸めない旨の注記が無い"
        _, _, notes2 = L.judge(is_business=biz, segments={"4516": "TOPIX Mid400"})
        assert any("呼値の単位に合わせています" in n for n in notes2)


class TestRules:
    def test_条件の日数(self):
        assert L.CONSECUTIVE_STOCK == 2      # 内国株は2営業日連続
        assert L.CONSECUTIVE_ETF == 1        # ETF等は1営業日

    def test_倍率(self):
        assert L.EXPAND_FACTOR == 4


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-v"]))


class TestRelease:
    """拡大が通常に戻る日。

    公式告示の注記（確認した10本すべて同じ文言）:
      「ストップ高（安）以外の値段で売買が成立した場合には、その翌営業日から
        通常の制限値幅に戻ります（ストップ高（安）値段でのみ売買が成立した
        場合や、売買がないままストップ高（安）気配で立会終了となった場合に
        おいては、制限値幅の拡大を継続します）」

    **解除の告示は出ない。** 四本値と売買高から推定するしかない。
    """

    @pytest.fixture
    def raws(self, tmp_path, monkeypatch):
        monkeypatch.setattr(L, "RAW_DIR", str(tmp_path))
        def put(day, stem, rows):
            folder = tmp_path / day
            folder.mkdir(exist_ok=True)
            pd.DataFrame(rows).to_csv(folder / f"{stem}.csv", index=False,
                                      encoding="cp932")
        return put

    # 3297 東武住販。2026-10-15 の告示で 10-16 から上限1,600円に拡大。
    # 基準値段1,760円・ストップ高3,360円・ストップ安1,360円。
    BARS_3297 = [
        {"date": "2026-10-14", "open": 1460, "high": 1460, "low": 1460,
         "close": 1460, "volume": 10400},
        {"date": "2026-10-15", "open": 1760, "high": 1760, "low": 1760,
         "close": 1760, "volume": 11500},
        {"date": "2026-10-16", "open": 1994, "high": 1995, "low": 1993,
         "close": 1994, "volume": 285000},
        {"date": "2026-10-19", "open": 1994, "high": 1994, "low": 1993,
         "close": 1993, "volume": 89400},
    ]

    def test_実例で戻る日が合う(self):
        got, why, on = L.release_date(self.BARS_3297, "2026-10-16",
                                      stop_high=3360, stop_low=1360, is_business=biz)
        assert got == "2026-10-19", got
        assert why == L.RELEASED and on == "2026-10-16"

    def test_ストップ値段以外で約定したら解除(self):
        off, why = L.traded_off_stop(self.BARS_3297[2], 3360, 1360)
        assert off is True and why == L.RELEASED

    def test_ストップ値段のみの約定は継続(self):
        bar = {"date": "2026-10-15", "open": 1760, "high": 1760, "low": 1760,
               "close": 1760, "volume": 11500}
        off, why = L.traded_off_stop(bar, 1760, 1160)
        assert off is False and why == L.CONTINUE_STOP_ONLY

    def test_売買高0は継続(self):
        bar = {"date": "x", "open": 1760, "high": 1760, "low": 1760,
               "close": 1760, "volume": 0}
        off, why = L.traded_off_stop(bar, 1760, 1160)
        assert off is False and why == L.CONTINUE_NO_TRADE

    def test_ストップ安側だけに張り付いても継続(self):
        bar = {"date": "x", "open": 400, "high": 400, "low": 400,
               "close": 400, "volume": 5000}
        off, why = L.traded_off_stop(bar, 2000, 400)
        assert off is False and why == L.CONTINUE_STOP_ONLY

    def test_四本値が無ければ判定しない(self):
        assert L.traded_off_stop(None, 100, 10) == (None, "四本値が無い")
        assert L.traded_off_stop({"date": "x"}, 100, 10)[0] is None

    def test_ストップ値段が分からなければ判定しない(self):
        bar = {"date": "x", "close": 100, "volume": 1}
        assert L.traded_off_stop(bar, None, None)[0] is None

    def test_効力発生日より前は見ない(self):
        # 10-14・10-15 は拡大前。ここを見て解除と言ってはいけない
        got, _why, on = L.release_date(self.BARS_3297, "2026-10-16",
                                       stop_high=3360, stop_low=1360, is_business=biz)
        assert on == "2026-10-16"

    def test_継続中なら戻る日を出さない(self):
        bars = [{"date": "2026-10-16", "open": 3360, "high": 3360, "low": 3360,
                 "close": 3360, "volume": 1000}]
        got, why, _on = L.release_date(bars, "2026-10-16", stop_high=3360,
                                       stop_low=1360, is_business=biz)
        assert got is None and why == L.CONTINUE_STOP_ONLY

    def test_四本値が1日も無ければNone(self):
        got, why, _on = L.release_date([], "2026-10-16", stop_high=3360,
                                       stop_low=1360, is_business=biz)
        assert got is None and "四本値が無い" in why

    def test_戻る日は営業日に送る(self):
        # 金曜に解除条件を満たしたら、戻るのは翌月曜
        bars = [{"date": "2026-10-16", "open": 1994, "high": 1995, "low": 1993,
                 "close": 1994, "volume": 285000}]
        got, _why, _on = L.release_date(bars, "2026-10-16", stop_high=3360,
                                        stop_low=1360, is_business=biz)
        assert got == "2026-10-19", "土日を飛ばしていない"

    def test_judgeの行に戻る日が入る(self, raws):
        raws("2026-10-14", L.STOCK_STEM, [{"コード": "3297", "種別": "1"}])
        raws("2026-10-15", L.STOCK_STEM, [{"コード": "3297", "種別": "1"}])
        import datetime as dt
        rows, _e, _n = L.judge(as_of=dt.date(2026, 10, 15), is_business=biz,
                               closes={"3297": 1760.0},
                               bars={"3297": self.BARS_3297}, days=5)
        assert len(rows) == 1
        r = rows[0]
        # 告示の数値と一致すること
        assert r["基準値段"] == 1760.0
        assert r["拡大後の制限値幅"] == 1600
        assert r["ストップ高"] == 3360.0 and r["ストップ安"] == 1360.0
        assert r["拡大の開始日"] == "2026-10-16"
        assert r["通常に戻る日"] == "2026-10-19"
        assert r["戻る判定の理由"] == L.RELEASED

    def test_四本値を渡さなければ継続中と出す(self, raws):
        raws("2026-10-14", L.STOCK_STEM, [{"コード": "3297", "種別": "1"}])
        raws("2026-10-15", L.STOCK_STEM, [{"コード": "3297", "種別": "1"}])
        import datetime as dt
        rows, _e, _n = L.judge(as_of=dt.date(2026, 10, 15), is_business=biz,
                               closes={"3297": 1760.0}, days=5)
        assert rows[0]["通常に戻る日"] == "（継続中）"
