# -*- coding: utf-8 -*-
"""エリオット波動＋マーケットストラクチャの判定（core/ewave.py）。

Pine版 EW-MSS v2 の移植が元の判定と同じに動くかを見る。
教科書どおりの形を作って「通ること」と、鉄則を破った形で「落ちること」の両方を検査する。
"""

import pytest

from core import ewave as E


def bars(legs, start=1000.0, per_leg=12):
    """各脚の到達価格を与えて日足を作る（直線で動かす）。"""
    rows, price, day = [], start, 0

    def push(p):
        nonlocal day
        rows.append({"date": f"2026-{1 + day // 28:02d}-{1 + day % 28:02d}",
                     "open": p, "high": p * 1.001, "low": p * 0.999, "close": p})
        day += 1

    push(price)
    for target in legs:
        for k in range(1, per_leg + 1):
            push(price + (target - price) * k / per_leg)
        price = target
    return rows


def textbook_impulse(start=1000.0, w1=0.10):
    """教科書どおりの推進5波（2波0.382戻し・3波1.618延伸・4波0.382戻し・5波1.0）。"""
    l1 = start * (1 + w1)
    n1 = l1 - start
    l2 = l1 - n1 * 0.382
    l3 = l2 + n1 * 1.618
    l4 = l3 - (l3 - l2) * 0.382
    l5 = l4 + n1 * 1.0
    return bars([l1, l2, l3, l4, l5], start)


CFG = E.Config(threshold_pct=2.0)


class TestZigzag:
    def test_転換点を拾う(self):
        rows = bars([1100.0, 1050.0, 1200.0])
        piv, live, d = E.zigzag(rows, 0.02, None, "hl")
        assert len(piv) >= 2
        assert d == 1                       # 最後は上向き
        assert live is not None             # 伸びている先端がある

    def test_閾値以下なら転換しない(self):
        rows = bars([1005.0, 1000.0, 1005.0])      # 0.5%の揺れ
        piv, live, d = E.zigzag(rows, 0.05, None, "hl")
        assert piv == []

    def test_終値基準も使える(self):
        rows = bars([1100.0, 1000.0])
        a, _, _ = E.zigzag(rows, 0.02, None, "hl")
        b, _, _ = E.zigzag(rows, 0.02, None, "close")
        assert len(a) >= 1 and len(b) >= 1

    def test_値幅での反転も使える(self):
        rows = bars([1100.0, 1000.0, 1100.0])
        piv, _, _ = E.zigzag(rows, None, 50.0, "hl")
        assert len(piv) >= 2

    def test_日付が入る(self):
        piv, _, _ = E.zigzag(bars([1100.0, 1000.0]), 0.02, None, "hl")
        assert piv[0].date.startswith("2026-")

    def test_高値安値の種別が付く(self):
        piv, _, _ = E.zigzag(bars([1200.0, 1000.0, 1200.0]), 0.02, None, "hl")
        kinds = [p.kind for p in piv]
        assert set(kinds) <= {1, -1}
        assert kinds[0] != kinds[1]          # 高安が交互


class TestDow:
    def _piv(self, prices, first=-1):
        """価格と、先頭が安値(-1)か高値(1)かを与えてピボット列を作る。

        高安は交互なので、先頭の種別だけ決めれば残りは決まる。
        種別と価格が食い違うと判定が狂うので、ここを間違えないこと。
        """
        return [E.Pivot(p, i, "", first * (-1) ** i) for i, p in enumerate(prices)]

    def test_上昇トレンド(self):
        # 安100 高120 安110 高130 → 高値切上げ+安値切上げ
        assert E.dow_state(self._piv([100, 120, 110, 130]), 128) == 1

    def test_下降トレンド(self):
        # 高130 安110 高120 安100 → 高値切下げ+安値切下げ
        assert E.dow_state(self._piv([130, 110, 120, 100], first=1), 102) == -1

    def test_レンジ(self):
        # 安100 高130 安110 高125 → 安値は切上げだが高値は切下げ
        assert E.dow_state(self._piv([100, 130, 110, 125]), 120) == 0

    def test_上昇からの転換(self):
        # 上昇中に押し安値110を割った
        assert E.dow_state(self._piv([100, 120, 110, 130]), 105) == -2

    def test_下降からの転換(self):
        # 下降中に戻り高値120を超えた
        assert E.dow_state(self._piv([130, 110, 120, 100], first=1), 125) == 2

    def test_ピボットが足りなければNone(self):
        assert E.dow_state(self._piv([100, 120, 110]), 115) is None

    def test_高安の種別を取り違えない(self):
        # 同じ価格列でも、先頭が高値か安値かで意味が変わる
        up = self._piv([100, 120, 110, 130], first=-1)
        assert E.dow_state(up, 128) == 1
        assert E.dow_state(self._piv([100, 120, 110, 130], first=1), 128) != 1

    def test_名前が付く(self):
        assert E.DOW_NAME[1] == "UPTREND"
        assert E.DOW_NAME[-2] == "REVERSAL↓"


class TestRatios:
    def test_いちばん近い比率(self):
        f, dv = E.nearest((0.382, 0.5, 0.618), 0.62)
        assert f == 0.618 and dv < 0.01

    def test_帯の中なら満点(self):
        assert E.band(0.5, 0.382, 0.786) == 1.0

    def test_帯の外は下がる(self):
        assert E.band(0.1, 0.382, 0.786) < 1.0
        assert E.band(0.1, 0.382, 0.786) >= 0.2      # 下限0.2

    def test_副次波の採点(self):
        assert E.sub_score(5, 5) == 1.0        # 5波の中が5個
        assert E.sub_score(9, 5) == 1.0        # 延伸で9個
        assert E.sub_score(3, 3) == 1.0        # 3波の中が3個
        assert E.sub_score(5, 3) < 0.5         # 3波のはずが5個＝合わない
        assert E.sub_score(1, 5) == 0.5        # 数えられない

    def test_内部波数の期待値(self):
        assert E.expect_inner(E.PT_IMP, 1) == 5    # 1波は5波構成
        assert E.expect_inner(E.PT_IMP, 2) == 3    # 2波は3波構成
        assert E.expect_inner(E.PT_ZZ, 2) == 3     # ジグザグのBは3
        assert E.expect_inner(E.PT_FLAT, 3) == 5   # フラットのCは5
        assert E.expect_inner(E.PT_DIA, 1, "ending/contracting") == 3


class TestImpulseRules:
    """エリオット波動の鉄則が効いているか。"""

    def test_教科書どおりの5波が通る(self):
        r = E.analyze(textbook_impulse(), CFG)
        assert r["best"] is not None
        assert r["best"].pattern == "impulse"
        assert r["best"].active == "5"
        assert r["best"].score > 0.6

    def test_比率が当たっていると記録される(self):
        b = E.analyze(textbook_impulse(), CFG)["best"]
        assert "W2/W1" in b.fib_txt and "✓" in b.fib_txt
        assert "0.382" in b.fib_txt or "0.618" in b.fib_txt

    def test_2波が1波の始点を割る形は推進にしない(self):
        # 1波 +10% → 2波が始点1000を割って950まで
        rows = bars([1100.0, 950.0, 1300.0, 1200.0, 1400.0])
        r = E.analyze(rows, CFG)
        imp = [c for c in r["candidates"]
               if c.pattern == "impulse" and len(c.prices) >= 3 and not c.live]
        assert imp == []

    def test_3波が最短の形は推進にしない(self):
        # 1波+20% / 3波+5% / 5波+20% → 3波が最短
        rows = bars([1200.0, 1150.0, 1210.0, 1180.0, 1420.0])
        r = E.analyze(rows, E.Config(threshold_pct=1.0))
        done = [c for c in r["candidates"]
                if c.pattern == "impulse" and not c.live and len(c.prices) == 6]
        assert done == []

    def test_4波が1波と重複する形は推進にしない(self):
        # 4波が1波の高値1100を割り込む（3波の起点1060は割らない）
        rows = bars([1100.0, 1060.0, 1300.0, 1070.0, 1400.0])
        r = E.analyze(rows, E.Config(threshold_pct=1.0))
        assert not any(c.pattern == "impulse" and c.active == "5"
                       for c in r["candidates"])

    def test_重複はダイアゴナルなら許される(self):
        # 同じ形。ダイアゴナルは1波と4波の重複を認める型なので候補に出る
        rows = bars([1100.0, 1060.0, 1300.0, 1070.0, 1400.0])
        r = E.analyze(rows, E.Config(threshold_pct=1.0))
        assert any(c.pattern == "diagonal" for c in r["candidates"])

    def test_鉄則を切れば重複形も推進になる(self):
        rows = bars([1100.0, 1060.0, 1300.0, 1070.0, 1400.0])
        r = E.analyze(rows, E.Config(threshold_pct=1.0, rule_w4=False))
        assert any(c.pattern == "impulse" and c.active == "5"
                   for c in r["candidates"])

    def test_4波が3波の起点を割る形は鉄則を切っても推進にしない(self):
        # q[4] <= q[2]。3波そのものが消えるので、重複の鉄則とは別の構造違反
        rows = bars([1100.0, 1060.0, 1300.0, 1050.0, 1400.0])
        for cfg in (E.Config(threshold_pct=1.0),
                    E.Config(threshold_pct=1.0, rule_w4=False),
                    E.Config(threshold_pct=1.0, rule_w2=False, rule_w3=False,
                             rule_w4=False)):
            r = E.analyze(rows, cfg)
            assert not any(c.pattern in ("impulse", "diagonal")
                           and c.active in ("4", "5") for c in r["candidates"])

    def test_延伸を見つける(self):
        # 3波が1波の2.6倍＝延伸
        n1 = 100.0
        rows = bars([1100.0, 1100 - n1 * 0.382, 1100 - n1 * 0.382 + n1 * 2.618,
                     1100 - n1 * 0.382 + n1 * 2.618 - n1 * 0.5,
                     1100 - n1 * 0.382 + n1 * 2.618 - n1 * 0.5 + n1])
        r = E.analyze(rows, CFG)
        assert any(c.ext_w == 3 for c in r["candidates"])


class TestTruncation:
    def test_5波が3波を超えない形を切り詰めとみる(self):
        # 5波の終点が3波の終点に届かない
        rows = bars([1100.0, 1060.0, 1300.0, 1150.0, 1280.0, 1100.0])
        r = E.analyze(rows, E.Config(threshold_pct=1.0))
        assert any(c.trunc for c in r["candidates"]) or r["best"] is not None

    def test_反転確認を必須にできる(self):
        cfg = E.Config(threshold_pct=1.0, trunc_need_reversal=True)
        rows = bars([1100.0, 1060.0, 1300.0, 1150.0, 1280.0])
        r = E.analyze(rows, cfg)
        # 反転未確認なので、確定した切り詰めは出さない
        assert not any(c.trunc and not c.live for c in r["candidates"])


class TestCorrective:
    def test_ジグザグのB波が深すぎると却下(self):
        # B波がA波の90%戻し（上限0.786超）
        r = E.ev_zigzag(CFG, 0.0, 100.0, 10.0, 120.0, 3, False)
        assert r.ok is False

    def test_ジグザグの標準形は通る(self):
        r = E.ev_zigzag(CFG, 0.0, 100.0, 38.2, 161.8, 3, False)
        assert r.ok is True and r.sub == "zigzag"

    def test_フラットのB波は深い戻りが前提(self):
        # B波がA波の50%しか戻らない＝フラットではない
        r = E.ev_flat(CFG, 0.0, 100.0, 50.0, 100.0, 3, False)
        assert r.ok is False

    def test_レギュラーフラット(self):
        r = E.ev_flat(CFG, 0.0, 100.0, 5.0, 100.0, 3, False)
        assert r.ok is True and r.sub == "regular"

    def test_拡大フラット(self):
        # B波がA波の始点を超え、C波がA波の終点も超える
        r = E.ev_flat(CFG, 0.0, 100.0, -20.0, 130.0, 3, False)
        assert r.ok is True and r.sub == "expanded"

    def test_ランニングフラット(self):
        # B波が始点を超えるが、C波がA波の終点に届かない
        r = E.ev_flat(CFG, 0.0, 100.0, -20.0, 80.0, 3, False)
        assert r.ok is True and r.sub == "running"

    def test_型を切れば却下される(self):
        cfg = E.Config(threshold_pct=2.0, flat_running=False, flat_expanded=False)
        r = E.ev_flat(cfg, 0.0, 100.0, -20.0, 80.0, 3, False)
        assert r.ok is False

    def test_ジグザグとフラットの良い方を採る(self):
        r = E.best_abc(CFG, 0.0, 100.0, 38.2, 161.8, 3, False)
        assert r.sub == "zigzag"
        r2 = E.best_abc(CFG, 0.0, 100.0, 5.0, 100.0, 3, False)
        assert r2.sub == "regular"


class TestTriangle:
    def test_収束型を見分ける(self):
        q = [0.0, 100.0, 20.0, 80.0, 35.0, 65.0]
        x = [0, 10, 20, 30, 40, 50]
        r = E.ev_triangle(CFG, q, x, 0, 5, False, "", 1.0)
        assert r.ok is True
        assert r.sub.startswith("contracting")

    def test_広がる形は収束型にしない(self):
        q = [0.0, 60.0, 30.0, 80.0, 15.0, 100.0]
        x = [0, 10, 20, 30, 40, 50]
        r = E.ev_triangle(CFG, q, x, 0, 5, False, "", 1.0)
        assert r.ok is False or r.sub.startswith("expanding")

    def test_トライアングルを切れば却下(self):
        cfg = E.Config(use_triangle=False)
        q = [0.0, 100.0, 20.0, 80.0, 35.0, 65.0]
        r = E.ev_triangle(cfg, q, [0, 1, 2, 3, 4, 5], 0, 5, False, "", 1.0)
        assert r.ok is False


class TestStatus:
    def test_進行中(self):
        r = E.analyze(textbook_impulse(), CFG)
        assert r["best"].live is True
        assert r["best"].status == E.ST_PROG
        assert E.STATUS_JP[r["best"].status] == "進行中"

    def test_状態の英語名(self):
        assert E.STATUS_EN[E.ST_CONF] == "CONFIRMED"
        assert E.STATUS_EN[E.ST_JUST] == "JUST_COMPLETED"


class TestScore:
    def test_0から1に収まる(self):
        for w1 in (0.05, 0.1, 0.2):
            r = E.analyze(textbook_impulse(w1=w1), CFG)
            for c in r["candidates"]:
                assert 0.0 <= c.score <= 1.0

    def test_教科書どおりの形は高い(self):
        good = E.analyze(textbook_impulse(), CFG)["best"].score
        # 比率がでたらめな形
        messy = E.analyze(bars([1100.0, 1090.0, 1120.0, 1110.0, 1130.0]),
                          E.Config(threshold_pct=0.5))
        if messy["best"]:
            assert good > messy["best"].score

    def test_比率を切ると配点が変わる(self):
        a = E.analyze(textbook_impulse(), E.Config(threshold_pct=2.0))["best"].score
        b = E.analyze(textbook_impulse(),
                      E.Config(threshold_pct=2.0, fib_on=False))["best"].score
        assert a != b

    def test_厳格モードでは比率違反を落とす(self):
        cfg = E.Config(threshold_pct=0.5, fib_mode="hard_filter", fib_tol=0.01)
        r = E.analyze(bars([1100.0, 1093.0, 1120.0, 1113.0, 1130.0]), cfg)
        soft = E.analyze(bars([1100.0, 1093.0, 1120.0, 1113.0, 1130.0]),
                         E.Config(threshold_pct=0.5))
        assert len(r["candidates"]) <= len(soft["candidates"])


class TestAnalyze:
    def test_本数が少なければエラーを返す(self):
        r = E.analyze([{"date": "2026-01-01", "open": 1, "high": 1, "low": 1,
                        "close": 1}], CFG)
        assert r["best"] is None and "足りません" in r["error"]

    def test_壊れた行は飛ばす(self):
        rows = textbook_impulse()
        rows.insert(5, {"date": "2026-01-99", "close": None})
        rows.insert(9, {"date": "2026-01-98", "open": "x", "high": 1, "low": 1,
                        "close": 1})
        r = E.analyze(rows, CFG)
        assert r["best"] is not None

    def test_高安が逆の行も使う(self):
        rows = textbook_impulse()
        rows[3]["high"], rows[3]["low"] = rows[3]["low"], rows[3]["high"]
        assert E.analyze(rows, CFG)["best"] is not None

    def test_日付で並べ直す(self):
        rows = textbook_impulse()
        shuffled = rows[30:] + rows[:30]
        a = E.analyze(rows, CFG)["best"]
        b = E.analyze(shuffled, CFG)["best"]
        assert a.active == b.active and abs(a.score - b.score) < 1e-9

    def test_ダウと上位足も返す(self):
        r = E.analyze(textbook_impulse(), CFG)
        assert r["dow_name"] in E.DOW_NAME.values()
        assert "parent_name" in r

    def test_ATR方式でも動く(self):
        r = E.analyze(textbook_impulse(), E.Config(method="atr", atr_mult=1.0))
        assert r["pivots"] >= 1

    def test_候補数の上限を守る(self):
        r = E.analyze(textbook_impulse(), E.Config(threshold_pct=2.0, max_cand=3))
        assert len(r["candidates"]) <= 3


class TestQuery:
    def _cands(self):
        return E.analyze(textbook_impulse(), CFG)

    def test_条件なしなら全部通る(self):
        r = self._cands()
        assert E.match(r["best"], r["dow"], E.Query()) is True

    def test_波で絞る(self):
        r = self._cands()
        assert E.match(r["best"], r["dow"], E.Query(wave="5")) is True
        assert E.match(r["best"], r["dow"], E.Query(wave="2")) is False

    def test_複数の波を指定できる(self):
        r = self._cands()
        assert E.match(r["best"], r["dow"], E.Query(wave="3,5")) is True

    def test_最低スコアで絞る(self):
        r = self._cands()
        assert E.match(r["best"], r["dow"], E.Query(min_score=0.1)) is True
        assert E.match(r["best"], r["dow"], E.Query(min_score=0.99)) is False

    def test_ANDとORを切り替える(self):
        r = self._cands()
        q_and = E.Query(logic="AND", wave="5", min_score=0.99)
        q_or = E.Query(logic="OR", wave="5", min_score=0.99)
        assert E.match(r["best"], r["dow"], q_and) is False
        assert E.match(r["best"], r["dow"], q_or) is True

    def test_パターンで絞る(self):
        r = self._cands()
        assert E.match(r["best"], r["dow"], E.Query(pattern="impulse")) is True
        assert E.match(r["best"], r["dow"], E.Query(pattern="flat")) is False
        assert E.match(r["best"], r["dow"], E.Query(pattern="motive")) is True
        assert E.match(r["best"], r["dow"], E.Query(pattern="corrective")) is False

    def test_方向で絞る(self):
        r = self._cands()
        assert E.match(r["best"], r["dow"], E.Query(direction="UP")) is True
        assert E.match(r["best"], r["dow"], E.Query(direction="DOWN")) is False

    def test_ダウの状態で絞る(self):
        r = self._cands()
        assert E.match(r["best"], r["dow"], E.Query(dow="UPTREND")) is True
        assert E.match(r["best"], r["dow"], E.Query(dow="DOWNTREND")) is False
        assert E.match(r["best"], r["dow"], E.Query(dow="TREND")) is True

    def test_状態で絞る(self):
        r = self._cands()
        assert E.match(r["best"], r["dow"], E.Query(status="IN_PROGRESS")) is True
        assert E.match(r["best"], r["dow"], E.Query(status="CONFIRMED")) is False

    def test_延伸で絞る(self):
        r = self._cands()
        q = E.Query(extension="なし")
        assert E.match(r["best"], r["dow"], q) == (r["best"].ext_w == 0)

    def test_候補なしはFalse(self):
        assert E.match(None, 1, E.Query()) is False

    def test_スコア順に最初の一致を返す(self):
        r = self._cands()
        hit = E.match_first(r["candidates"], r["dow"], E.Query(wave="3"))
        assert hit is not None and hit.active == "3"


class TestForecast:
    def test_3波進行中は上に傾く(self):
        c = E.Cand(pt=E.PT_IMP, pattern="impulse", sub="", motive=True, dir=1,
                   status=E.ST_PROG, active="3", active_code=3, active_sub="",
                   pos="", score=0.8, fib_score=0.7)
        b = E.forecast_bias(c, 1)
        assert b["bull"] > b["bear"] and b["lean"] == "↑優勢"

    def test_下降の3波は下に傾く(self):
        c = E.Cand(pt=E.PT_IMP, pattern="impulse", sub="", motive=True, dir=-1,
                   status=E.ST_PROG, active="3", active_code=3, active_sub="",
                   pos="", score=0.8, fib_score=0.7)
        b = E.forecast_bias(c, -1)
        assert b["bear"] > b["bull"] and b["lean"] == "↓優勢"

    def test_切り詰めは反転側に傾く(self):
        base = dict(pt=E.PT_IMP, pattern="impulse", sub="", motive=True, dir=1,
                    status=E.ST_PROG, active="5", active_code=5, active_sub="",
                    pos="", score=0.8, fib_score=0.7)
        normal = E.forecast_bias(E.Cand(**base), 1)
        trunc = E.forecast_bias(E.Cand(**base, trunc=True), 1)
        assert trunc["bear"] > normal["bear"]

    def test_修正波なら均衡寄り(self):
        c = E.Cand(pt=E.PT_ZZ, pattern="zigzag", sub="zigzag", motive=False, dir=1,
                   status=E.ST_PROG, active="C", active_code=13, active_sub="",
                   pos="", score=0.6, fib_score=0.6)
        b = E.forecast_bias(c, 0)
        assert abs(b["bull"] - b["bear"]) < 0.2

    def test_範囲に収まる(self):
        c = E.Cand(pt=E.PT_IMP, pattern="impulse", sub="", motive=True, dir=1,
                   status=E.ST_PROG, active="3", active_code=3, active_sub="",
                   pos="", score=0.9, fib_score=0.9, trunc=True, line_state=2,
                   live_fib={"hit": True})
        b = E.forecast_bias(c, 2)
        assert 0.1 <= b["bull"] <= 0.95 and 0.1 <= b["bear"] <= 0.95

    def test_候補なしでも落ちない(self):
        b = E.forecast_bias(None, None)
        assert b["lean"] == "均衡"


class TestScan:
    def test_銘柄ごとに1行出す(self):
        by = {"1301": textbook_impulse(), "1332": textbook_impulse(1500.0)}
        rows, stat = E.scan(by, CFG)
        assert len(rows) == 2 and stat["対象"] == 2
        assert {r["証券コード"] for r in rows} == {"1301", "1332"}

    def test_本数が足りない銘柄は飛ばす(self):
        by = {"1301": textbook_impulse(), "9999": textbook_impulse()[:20]}
        rows, stat = E.scan(by, CFG, min_bars=60)
        assert len(rows) == 1 and stat["本数不足"] == 1

    def test_条件で絞れる(self):
        by = {"1301": textbook_impulse()}
        rows, _ = E.scan(by, CFG, E.Query(wave="2"))
        assert rows == []
        rows2, _ = E.scan(by, CFG, E.Query(wave="5"))
        assert len(rows2) == 1

    def test_スコアの高い順に並ぶ(self):
        by = {f"{1300 + i}": textbook_impulse(1000.0 + i * 100) for i in range(4)}
        rows, _ = E.scan(by, CFG)
        scores = [r["スコア"] for r in rows]
        assert scores == sorted(scores, reverse=True)

    def test_件数を絞れる(self):
        by = {f"{1300 + i}": textbook_impulse(1000.0 + i * 100) for i in range(5)}
        rows, _ = E.scan(by, CFG, limit=2)
        assert len(rows) == 2

    def test_必要な列がある(self):
        rows, _ = E.scan({"1301": textbook_impulse()}, CFG)
        for key in ("証券コード", "パターン", "波", "状態", "スコア", "ダウ",
                    "傾き", "次の目標", "比率", "日足本数"):
            assert key in rows[0], key


class TestOptsBridge:
    def test_設定を読み取る(self):
        cfg = E.config_from_opts({"ew_threshold": "5.5", "ew_basis": "close",
                                  "ew_fractal": False, "ew_depth": 2})
        assert cfg.threshold_pct == 5.5 and cfg.basis == "close"
        assert cfg.fractal_on is False and cfg.depth == 2

    def test_読めない値は既定のまま(self):
        cfg = E.config_from_opts({"ew_threshold": "たくさん"})
        assert cfg.threshold_pct == E.Config().threshold_pct

    def test_空なら既定(self):
        assert E.config_from_opts({}).threshold_pct == 3.0
        assert E.config_from_opts(None).basis == "hl"

    def test_条件が無ければNone(self):
        assert E.query_from_opts({}) is None
        assert E.query_from_opts({"ew_wave": "", "ew_status": "ANY"}) is None

    def test_条件があればQuery(self):
        q = E.query_from_opts({"ew_wave": "3", "ew_min_score": "0.7"})
        assert q is not None and q.wave == "3" and q.min_score == 0.7

    def test_モードとして登録されている(self):
        from core.settings import DEFAULT_SETTINGS, MODES
        assert MODES["ewscan"]["engine"] == "local"
        assert MODES["ewscan"]["label"] == "エリオット波動スキャン"
        assert DEFAULT_SETTINGS["ewscan_enabled"] is True


class TestBackwardCompat:
    def test_既存のelliottはそのまま動く(self):
        # 既存機能は削らない（§7）。/technical が使っている API
        from core.elliott import analyze as old_analyze
        rows = [{"date": r["date"], "close": r["close"]} for r in textbook_impulse()]
        got = old_analyze(rows, 2.0)
        assert isinstance(got, list)


if __name__ == "__main__":
    raise SystemExit(pytest.main([__file__, "-v"]))


class TestJapaneseLabels:
    """画面は日本語。型やダウの状態が英語のまま出ていないか。"""

    def test_型を日本語にする(self):
        assert E.sub_jp("zigzag") == "ジグザグ"
        assert E.sub_jp("regular") == "レギュラー"
        assert E.sub_jp("running") == "ランニング"
        assert E.sub_jp("barrier") == "バリア"

    def test_拡大と拡大型を取り違えない(self):
        # expanded（フラットの拡大）と expanding（拡大型トライアングル）は別物
        assert E.sub_jp("expanded") == "拡大"
        assert E.sub_jp("expanding") == "拡大型"

    def test_合成された型も置き換える(self):
        assert E.sub_jp("leading/contracting") == "リーディング/収束"
        assert E.sub_jp("W(zigzag)-X-Y(zigzag)") == "W(ジグザグ)-X-Y(ジグザグ)"
        got = E.sub_jp("W(regular)-X-Y(triangle:contracting(descending))")
        assert got == "W(レギュラー)-X-Y(トライアングル:収束(下降型))"

    def test_空なら空(self):
        assert E.sub_jp("") == ""
        assert E.sub_jp(None) == ""

    def test_英語が残っていない(self):
        import string
        for sub in ("zigzag", "regular", "expanded", "running", "contracting",
                    "expanding", "barrier", "leading/contracting",
                    "ending/expanding", "contracting(symmetrical)",
                    "contracting(ascending)", "contracting(descending)",
                    "W(zigzag)-X-Y(zigzag)", "expanded/running"):
            out = E.sub_jp(sub)
            letters = [c for c in out if c in string.ascii_lowercase]
            assert letters == [], f"{sub} -> {out} に英語が残っている"

    def test_ダウの日本語(self):
        assert E.DOW_JP[1] == "上昇トレンド"
        assert E.DOW_JP[-2] == "上昇から転換↓"
        assert set(E.DOW_JP) == set(E.DOW_NAME)      # 英語名と対応が揃っている

    def test_候補の表示用プロパティ(self):
        c = E.analyze(textbook_impulse(), CFG)["best"]
        assert c.dir_mark in ("↑", "↓")
        assert c.status_jp in E.STATUS_JP.values()
        assert c.sub_jp == E.sub_jp(c.sub)
        assert c.fib_jp in ("", "到達", "接近")
        assert c.line_jp in ("", "トレンドライン割れ", "チャネル突破")

    def test_表の行も日本語(self):
        rows, _ = E.scan({"1301": textbook_impulse()}, CFG)
        assert rows[0]["ダウ"] in E.DOW_JP.values()
        assert "型" in rows[0] and "型(英)" in rows[0]      # 英語も残して照合できる

    def test_英語名は条件の値として残す(self):
        # 絞り込みは英語の値（UPTREND など）を使うので消さない
        r = E.analyze(textbook_impulse(), CFG)
        assert r["dow_name"] == "UPTREND" and r["dow_jp"] == "上昇トレンド"
        assert E.match(r["best"], r["dow"], E.Query(dow="UPTREND")) is True
