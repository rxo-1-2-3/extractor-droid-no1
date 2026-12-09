# -*- coding: utf-8 -*-
"""エリオット波動＋マーケットストラクチャの判定エンジン（Pine版 EW-MSS v2 の移植）。

既存の core/elliott.py は「推進5波とその後のABC」を素朴に見るだけだった。
ここはいただいた Pine Script（Elliott & Market Structure Simulator + Screener）の
判定手法をそのまま Python に移したもので、次を扱う。

  パターン  インパルス / ダイアゴナル / ジグザグ / フラット / トライアングル
            / 複合波（W-X-Y・W-X-Y-X-Z）
  鉄則      2波は1波の始点を割らない・3波は最短にならない・4波は1波と重複しない
  挙動      延伸（1/3/5波）・トランケーション（切り詰め）
  比率      フィボナッチの到達／接近（戻し・延伸・共通の3系統）
  構造      フラクタル（副次波の数で5波/3波らしさを採点）・上位足の向き
  状態      進行中 / 直近確定 / 確定（反転確認済み）
  ライン    トレンドライン割れ・チャネル突破
  採点      規則×比率×ガイドライン×副次波 を重み付けし、パターンの事前確率と
            完成度・文脈で補正して 0〜1 に収める

描画・テーブル・アラートは移していない（この道具は画面ではなく銘柄選別に使う）。
通信もしない。保存済みの日足を読んで判定するだけ。
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, field

# ── パターン種別 ─────────────────────────────────────────────────────────
PT_IMP = 1       # インパルス（推進5波）
PT_DIA = 2       # ダイアゴナル（斜めの5波）
PT_ZZ = 3        # ジグザグ（A-B-C / 5-3-5）
PT_FLAT = 4      # フラット（A-B-C / 3-3-5）
PT_TRI = 5       # トライアングル（A-B-C-D-E）
PT_WXY = 6       # 複合波 W-X-Y（ダブルスリー）
PT_WXYT = 7      # 複合波 W-X-Y（Yがトライアングル）
PT_WXYZ = 8      # 複合波 W-X-Y-X-Z（トリプルスリー）
PT_POST1 = 9     # 修正完了後の1波（派生候補）
PT_POSTA = 10    # 推進完了後のA波（派生候補）

ST_PROG = 1      # 進行中
ST_JUST = 2      # 直近確定
ST_CONF = 3      # 確定（反転を確認）

PHI = 1.61803398875
INVPHI = 0.61803398875

PATTERN_NAME = {
    PT_IMP: "impulse", PT_DIA: "diagonal", PT_ZZ: "zigzag", PT_FLAT: "flat",
    PT_TRI: "triangle", PT_WXY: "complex_wxy", PT_WXYT: "complex_wxy",
    PT_WXYZ: "complex_wxy", PT_POST1: "impulse", PT_POSTA: "zigzag",
}
PATTERN_JP = {
    "impulse": "インパルス", "diagonal": "ダイアゴナル", "zigzag": "ジグザグ",
    "flat": "フラット", "triangle": "トライアングル", "complex_wxy": "複合波",
}
# パターンごとの事前確率（出やすさ）。Pine版の f_prior と同じ値。
PRIOR = {PT_IMP: 1.0, PT_DIA: 0.85, PT_ZZ: 0.95, PT_FLAT: 0.9, PT_TRI: 0.8,
         PT_WXY: 0.82, PT_WXYT: 0.78, PT_WXYZ: 0.75, PT_POST1: 0.8, PT_POSTA: 0.8}
# 総脚数（完成度の分母）
TOTAL_LEGS = {PT_IMP: 5, PT_DIA: 5, PT_TRI: 5, PT_ZZ: 3, PT_FLAT: 3,
              PT_WXY: 7, PT_WXYT: 9, PT_WXYZ: 11, PT_POST1: 1, PT_POSTA: 1}
# 波のラベル列（先頭は起点）
LABELS = {
    PT_IMP: ("0", "1", "2", "3", "4", "5"),
    PT_DIA: ("0", "1", "2", "3", "4", "5"),
    PT_ZZ: ("-", "A", "B", "C"),
    PT_FLAT: ("-", "A", "B", "C"),
    PT_TRI: ("-", "A", "B", "C", "D", "E"),
    PT_WXY: ("-", "a", "b", "W", "X", "a", "b", "Y"),
    PT_WXYT: ("-", "a", "b", "W", "X", "a", "b", "c", "d", "Y"),
    PT_WXYZ: ("-", "a", "b", "W", "X", "a", "b", "Y", "X", "a", "b", "Z"),
    PT_POST1: ("-", "1"),
    PT_POSTA: ("-", "A"),
}
WAVE_CODE = {"1": 1, "2": 2, "3": 3, "4": 4, "5": 5,
             "A": 11, "B": 12, "C": 13, "D": 14, "E": 15,
             "W": 21, "X": 22, "Y": 23, "Z": 24}
STATUS_JP = {ST_PROG: "進行中", ST_JUST: "直近確定", ST_CONF: "確定"}
STATUS_EN = {ST_PROG: "IN_PROGRESS", ST_JUST: "JUST_COMPLETED", ST_CONF: "CONFIRMED"}
DOW_NAME = {1: "UPTREND", -1: "DOWNTREND", 0: "RANGE", 2: "REVERSAL↑", -2: "REVERSAL↓"}
# 画面には日本語で出す。英語名は絞り込み条件の値として使うので残す。
DOW_JP = {1: "上昇トレンド", -1: "下降トレンド", 0: "レンジ",
          2: "下降から転換↑", -2: "上昇から転換↓"}
# 型の名前（Pine版は英語）。長い語から順に置き換えないと expanded/expanding を取り違える。
SUB_JP = (
    ("contracting", "収束"), ("expanding", "拡大型"), ("symmetrical", "対称"),
    ("ascending", "上昇型"), ("descending", "下降型"), ("expanded", "拡大"),
    ("running", "ランニング"), ("regular", "レギュラー"), ("barrier", "バリア"),
    ("leading", "リーディング"), ("ending", "エンディング"),
    ("triangle", "トライアングル"), ("zigzag", "ジグザグ"), ("flat", "フラット"),
)


def sub_jp(sub):
    """型の名前を日本語にする。W(zigzag)-X-Y(regular) のような合成形も置き換える。"""
    if not sub:
        return ""
    out = sub
    for en, ja in SUB_JP:
        out = re.sub(rf"\b{en}\b", ja, out)
    return out
ROMAN = {1: "i", 2: "ii", 3: "iii", 4: "iv", 5: "v", 6: "vi", 7: "vii", 8: "viii", 9: "ix"}
LETTER = {1: "a", 2: "b", 3: "c", 4: "d", 5: "e"}


# ── 設定 ─────────────────────────────────────────────────────────────────
@dataclass
class Config:
    """判定の設定。Pine版の input をそのまま持つ（既定値も同じ）。"""

    # ピボット
    threshold_pct: float = 3.0          # ZigZag閾値（%）
    basis: str = "hl"                   # hl=高安 / close=終値
    method: str = "zigzag"              # zigzag / atr
    atr_len: int = 14
    atr_mult: float = 3.0
    # 推進波の鉄則
    rule_w2: bool = True                # 2波は1波の始点を割らない
    rule_w3: bool = True                # 3波は最短にならない
    w3_basis: str = "length"            # length=値幅 / duration=期間
    rule_w4: bool = True                # 4波は1波と重複しない
    # ダイアゴナル
    dia_types: str = "both"             # both / leading / ending
    dia_shapes: str = "both"            # both / contracting / expanding
    dia_overlap: bool = True            # 4波と1波の重複を許容
    dia_inner: str = "auto"             # auto / 5-3-5-3-5 / 3-3-3-3-3
    # 修正波
    zz_b_ref: float = 0.618
    zz_b_max: float = 0.786
    flat_regular: bool = True
    flat_expanded: bool = True
    flat_running: bool = True
    flat_b_min: float = 0.9
    flat_b_max: float = 1.382
    x_max: float = 1.0                  # 複合波X波の上限戻り率
    wxyz: bool = True                   # トリプルスリーも見る
    # 挙動
    ext_on: bool = True
    ext_w1: bool = True
    ext_w3: bool = True
    ext_w5: bool = True
    ext_min: float = 1.618
    trunc_on: bool = True
    trunc_need_reversal: bool = True
    trunc_eps_pct: float = 0.0
    # フィボナッチ
    fib_on: bool = True
    fib_mode: str = "soft_score"        # soft_score / hard_filter
    fib_ret: tuple = (0.236, 0.382, 0.5, 0.618, 0.786)
    fib_ext: tuple = (1.0, 1.272, 1.618, 2.0, 2.618)
    fib_tol: float = 0.05
    # フラクタル
    fractal_on: bool = True
    depth: int = 3
    sub_mult: float = 0.4
    parent_mult: float = 2.5
    # 検出するパターン
    use_impulse: bool = True
    use_diagonal: bool = True
    use_zigzag: bool = True
    use_flat: bool = True
    use_triangle: bool = True
    use_wxy: bool = True
    use_channel: bool = True
    # 出力
    max_cand: int = 20

    @property
    def fib_uni(self):
        """戻し＋延伸をまとめた比率（共通系）。"""
        out = list(self.fib_ret)
        for v in self.fib_ext:
            if v not in out:
                out.append(v)
        return tuple(sorted(out))

    def ratios(self, kind):
        """kind: 0=戻し / 1=延伸 / 2=共通"""
        return self.fib_ret if kind == 0 else self.fib_ext if kind == 1 else self.fib_uni

    def pattern_on(self, pt):
        return {
            PT_IMP: self.use_impulse, PT_DIA: self.use_diagonal,
            PT_ZZ: self.use_zigzag, PT_FLAT: self.use_flat,
            PT_TRI: self.use_triangle, PT_WXY: self.use_wxy,
            PT_WXYT: self.use_wxy and self.use_triangle,
            PT_WXYZ: self.use_wxy and self.wxyz,
        }.get(pt, True)


# ── ピボット（ZigZag）とダウ理論 ──────────────────────────────────────────
@dataclass
class Pivot:
    price: float
    index: int
    date: str = ""
    kind: int = 0        # 1=高値 / -1=安値


def _atr(rows, length):
    """平均真の値幅。rows は {high, low, close} の並び。"""
    if len(rows) < 2:
        return None
    trs = []
    for i in range(1, len(rows)):
        h, lo = rows[i]["high"], rows[i]["low"]
        pc = rows[i - 1]["close"]
        trs.append(max(h - lo, abs(h - pc), abs(lo - pc)))
    if not trs:
        return None
    use = trs[-length:] if len(trs) > length else trs
    return sum(use) / len(use)


def zigzag(rows, pct=None, amount=None, basis="hl"):
    """価格の転換点を拾う。Pine版 zzStep と同じ進み方。

    rows: [{date, open, high, low, close}] の時系列（古い順）
    pct : 反転率（0.03 = 3%）。amount を使うときは None でよい
    amount: 値幅での反転幅（ATR×倍率）。pct と排他

    戻り値は確定したピボットの一覧と、未確定の極値（extreme）。
    未確定の極値は「いま伸びている波」の先端で、進行中の波の評価に使う。
    """
    use_pct = pct is not None
    out: list[Pivot] = []
    direction = 0
    hi_p = lo_p = None
    hi_i = lo_i = 0
    ext_p = None
    ext_i = 0

    for i, row in enumerate(rows):
        if basis == "close":
            hi = lo = row["close"]
        else:
            hi = max(row["high"], row["open"], row["close"])
            lo = min(row["low"], row["open"], row["close"])

        if direction == 0:
            if hi_p is None or hi >= hi_p:
                hi_p, hi_i = hi, i
            if lo_p is None or lo <= lo_p:
                lo_p, lo_i = lo, i
            ok = (hi_p >= lo_p * (1.0 + pct)) if use_pct else (
                amount is not None and hi_p - lo_p >= amount)
            if ok and hi_i != lo_i:
                if lo_i < hi_i:
                    out.append(Pivot(lo_p, lo_i, rows[lo_i].get("date", ""), -1))
                    direction, ext_p, ext_i = 1, hi_p, hi_i
                else:
                    out.append(Pivot(hi_p, hi_i, rows[hi_i].get("date", ""), 1))
                    direction, ext_p, ext_i = -1, lo_p, lo_i
        elif direction == 1:
            if hi > ext_p:
                ext_p, ext_i = hi, i
            else:
                rev = (lo <= ext_p * (1.0 - pct)) if use_pct else (
                    amount is not None and ext_p - lo >= amount)
                if rev:
                    out.append(Pivot(ext_p, ext_i, rows[ext_i].get("date", ""), 1))
                    direction, ext_p, ext_i = -1, lo, i
        else:
            if lo < ext_p:
                ext_p, ext_i = lo, i
            else:
                rev = (hi >= ext_p * (1.0 + pct)) if use_pct else (
                    amount is not None and hi - ext_p >= amount)
                if rev:
                    out.append(Pivot(ext_p, ext_i, rows[ext_i].get("date", ""), -1))
                    direction, ext_p, ext_i = 1, hi, i

    live = None
    if direction != 0 and ext_p is not None:
        live = Pivot(ext_p, ext_i, rows[ext_i].get("date", "") if ext_i < len(rows) else "",
                     1 if direction == 1 else -1)
    return out, live, direction


def dow_state(pivots, close):
    """ダウ理論の状態。1=上昇 / -1=下降 / 0=レンジ / ±2=転換。

    直近4つのピボットから高値・安値の切り上げ/切り下げを見る。
    トレンド中に直近の押し安値（戻り高値）を抜けたら転換（±2）。
    """
    n = len(pivots)
    if n < 4:
        return None
    last_hi = pivots[n - 1].kind == 1
    h1 = pivots[n - 1].price if last_hi else pivots[n - 2].price
    h0 = pivots[n - 3].price if last_hi else pivots[n - 4].price
    l1 = pivots[n - 2].price if last_hi else pivots[n - 1].price
    l0 = pivots[n - 4].price if last_hi else pivots[n - 3].price
    st = 1 if (h1 > h0 and l1 > l0) else -1 if (h1 < h0 and l1 < l0) else 0
    if st == 1 and close < l1:
        st = -2
    elif st == -1 and close > h1:
        st = 2
    return st


def sub_count(sub_pivots, x0, x1):
    """x0〜x1 の間に副次ピボットが何個あるか（＝内部の波の数）。"""
    cnt = 0
    for p in reversed(sub_pivots):
        if p.index <= x0:
            break
        if p.index < x1:
            cnt += 1
    return cnt + 1


# ── 比率の当てはめ ───────────────────────────────────────────────────────
def nearest(ratios, r):
    """比率リストの中でいちばん近いものと、その相対誤差。"""
    best, best_dev = None, 1e10
    for f in ratios:
        dv = abs(r - f) / f
        if dv < best_dev:
            best, best_dev = f, dv
    return best, best_dev


def band(r, lo, hi):
    """lo〜hi に収まっていれば1.0、外れるほど下がる（最低0.2）。"""
    w = max(hi - lo, 0.05)
    dd = (lo - r) if r < lo else (r - hi) if r > hi else 0.0
    return max(0.2, 1.0 - dd / w)


def sub_score(cnt, expected):
    """副次波の数から「5波らしさ/3波らしさ」を採点する。

    5波を期待する波の中が5個（または延伸で9個）なら満点。
    3波を期待する波の中が3個（7・11個も複合として可）なら満点。
    """
    if cnt <= 1:
        return 0.5
    if expected == 5:
        return 1.0 if cnt in (5, 9) else 0.6 if cnt == 7 else 0.3 if cnt == 3 else 0.4
    return 1.0 if cnt in (3, 7, 11) else 0.35 if cnt == 5 else 0.4


def expect_inner(pt, k, sub=""):
    """pt の第k波の内部が何波構成であるべきか（5 or 3）。"""
    if pt == PT_IMP:
        return 5 if k % 2 == 1 else 3
    if pt == PT_DIA:
        in3 = (sub or "").startswith("ending")
        return 3 if in3 else (5 if k % 2 == 1 else 3)
    if pt == PT_ZZ:
        return 3 if k == 2 else 5
    if pt == PT_FLAT:
        return 5 if k == 3 else 3
    return 3


def expect_abc(kind, k):
    """ABCの第k波の内部波数。ジグザグ=5-3-5 / フラット=3-3-5。"""
    if "zigzag" in (kind or ""):
        return 3 if k == 2 else 5
    return 5 if k == 3 else 3


# ── 評価のアキュムレータ ─────────────────────────────────────────────────
@dataclass
class Eval:
    ok: bool = True
    rule: float = 1.0           # 規則の満たし具合（違反すると落ちる／甘い違反は減点）
    fib_sum: float = 0.0
    fib_n: int = 0
    fib_fail: bool = False
    g_sum: float = 0.0          # ガイドライン（よくある形か）
    g_n: int = 0
    s_sum: float = 0.0          # 副次波の整合
    s_n: int = 0
    sub: str = ""
    fib_txt: str = ""
    ext_w: int = 0
    trunc: bool = False
    motive: bool = False

    def add_fib(self, cfg, r, kind, name):
        if r is None or not math.isfinite(r) or r <= 0:
            return self
        f, dv = nearest(cfg.ratios(kind), r)
        if f is not None:
            self.fib_sum += max(0.0, 1.0 - dv / (3.0 * cfg.fib_tol))
            self.fib_n += 1
            if dv > cfg.fib_tol:
                self.fib_fail = True
            mark = "✓" if dv <= cfg.fib_tol else ""
            self.fib_txt += f"{name}={r:.3f}({f}{mark}) "
        return self

    def add_guide(self, v):
        self.g_sum += v
        self.g_n += 1
        return self

    def add_sub(self, v):
        self.s_sum += v
        self.s_n += 1
        return self

    def absorb(self, other):
        if not other.ok:
            self.ok = False
        self.rule *= other.rule
        self.fib_sum += other.fib_sum
        self.fib_n += other.fib_n
        self.fib_fail = self.fib_fail or other.fib_fail
        self.g_sum += other.g_sum
        self.g_n += other.g_n
        self.s_sum += other.s_sum
        self.s_n += other.s_n
        self.fib_txt += other.fib_txt
        return self

    def quality(self):
        """ジグザグ案とフラット案を比べるときの物差し。"""
        return ((self.fib_sum / self.fib_n if self.fib_n else 0.5)
                + (self.g_sum / self.g_n if self.g_n else 0.5))


def _sub_add(e, cfg, sc, k, expected, done):
    if cfg.fractal_on and cfg.depth >= 2 and done and len(sc) >= k:
        e.add_sub(sub_score(sc[k - 1], expected))
    return e


# ── パターン別の評価 ─────────────────────────────────────────────────────
def ev_zigzag(cfg, a0, a1, a2, a3, nk, live, tag=""):
    """ジグザグ（A-B-C / 5-3-5）。B波の戻りが深すぎると却下。"""
    r = Eval(sub="zigzag")
    if not cfg.use_zigzag:
        r.ok = False
        return r
    lA = a1 - a0
    if lA == 0:
        r.ok = False
        return r
    if nk >= 2 and a2 is not None:
        rB = (a1 - a2) / lA
        confirmed_b = nk > 2 or not live
        if rB >= cfg.zz_b_max:
            r.ok = False
        elif confirmed_b:
            r.add_fib(cfg, rB, 0, tag + "B/A")
            r.add_guide(max(0.2, 1.0 - abs(rB - cfg.zz_b_ref) / 0.4))
    if r.ok and nk >= 3 and a3 is not None:
        if a3 <= a1:                      # C波がA波の終点を超えない
            if live:
                r.rule *= 0.75
            else:
                r.ok = False
        if r.ok and not live:
            rC = (a3 - a2) / lA
            r.add_fib(cfg, rC, 2, tag + "C/A")
            r.add_guide(band(rC, 0.618, 1.618))
    return r


def ev_flat(cfg, a0, a1, a2, a3, nk, live, tag=""):
    """フラット（A-B-C / 3-3-5）。B波の戻り率でレギュラー/拡大/ランニングを分ける。"""
    r = Eval(sub="regular")
    lA = a1 - a0
    if not cfg.use_flat or nk < 2 or a2 is None or lA == 0:
        r.ok = False
        return r
    rB = (a1 - a2) / lA
    confirmed_b = nk > 2 or not live
    if rB > cfg.flat_b_max or rB < cfg.flat_b_min:
        r.ok = False
        return r
    b_over = rB > 1.05                    # B波がA波の始点を超えた
    if confirmed_b:
        r.add_fib(cfg, rB, 2, tag + "B/A")
    if nk >= 3 and a3 is not None:
        c_beyond = a3 > a1
        c_near = a3 >= a1 - 0.1 * lA
        st = "regular"
        if b_over:
            st = "expanded" if c_beyond else "running"
            if live and not c_beyond and not cfg.flat_running and cfg.flat_expanded:
                st = "expanded"
                r.rule *= 0.8
        elif not c_near:
            if live:
                r.rule *= 0.8
            else:
                r.ok = False
        r.sub = st
        allowed = ((st == "regular" and cfg.flat_regular)
                   or (st == "expanded" and cfg.flat_expanded)
                   or (st == "running" and cfg.flat_running))
        if not allowed:
            r.ok = False
        if r.ok and not live:
            rC = (a3 - a2) / lA
            r.add_fib(cfg, rC, 2, tag + "C/A")
            r.add_guide(band(rC, 0.95, 1.272) if st == "regular"
                        else band(rC, 1.272, 2.0) if st == "expanded"
                        else band(rC, 0.5, 1.0))
            if st == "expanded":
                r.add_guide(band(rB, 1.1, 1.382))
    else:
        r.sub = "expanded/running" if b_over else "regular"
        if not ((cfg.flat_expanded or cfg.flat_running) if b_over else cfg.flat_regular):
            r.ok = False
    return r


def best_abc(cfg, a0, a1, a2, a3, nk, live, tag=""):
    """ジグザグ案とフラット案の、質の高い方を採る。"""
    r1 = ev_zigzag(cfg, a0, a1, a2, a3, nk, live, tag)
    r2 = ev_flat(cfg, a0, a1, a2, a3, nk, live, tag)
    if not r1.ok or (r2.ok and r2.quality() > r1.quality()):
        return r2
    return r1


def ev_triangle(cfg, q, x, s, nk, live, tag="", d=1.0):
    """トライアングル（A-B-C-D-E）。収束型/拡大型と、上昇/下降/対称を見分ける。"""
    r = Eval(sub="contracting")
    if not cfg.use_triangle or nk < 3:
        r.ok = False
        return r
    a1, a2, a3 = q[s + 1], q[s + 2], q[s + 3]
    contr = a3 < a1
    if nk >= 4:
        a4 = q[s + 4]
        if contr:
            if a4 <= a2:
                r.ok = False
        elif a4 >= a2:
            if nk > 4 or not live:
                r.ok = False
            else:
                r.rule *= 0.8
    if r.ok and nk >= 5:
        a5 = q[s + 5]
        if contr:
            if a5 >= a3:
                r.ok = False
        elif a5 <= a3:
            if live:
                r.rule *= 0.8
            else:
                r.ok = False
    shape = "contracting" if contr else "expanding"
    if r.ok and contr and nk >= 4:
        a4b = q[s + 4]
        x1, x2 = x[s + 1], x[s + 2]
        s_ac = (a3 - a1) / max(1, x[s + 3] - x1)
        s_bd = (a4b - a2) / max(1, x[s + 4] - x2)
        span = max(1, x[s + 4] - x1)
        hgt = max(a1 - a2, 1e-10)
        ac_flat = abs(s_ac) * span < 0.12 * hgt
        bd_flat = abs(s_bd) * span < 0.12 * hgt
        up_flat = ac_flat if d > 0 else bd_flat
        lo_flat = bd_flat if d > 0 else ac_flat
        up_s = s_ac if d > 0 else -s_bd
        lo_s = s_bd if d > 0 else -s_ac
        shape = ("contracting(ascending)" if (up_flat and lo_s > 0)
                 else "contracting(descending)" if (lo_flat and up_s < 0)
                 else "contracting(symmetrical)")
        den = s_ac - s_bd
        if den != 0:
            x_apex = (a2 - a1 + s_ac * x1 - s_bd * x2) / den
            r.add_guide(1.0 if x_apex > x[s + 4] else 0.5)   # 頂点が先にあるか
    r.sub = shape
    if r.ok:
        for k in range(2, nk + 1):
            if k < nk or not live:
                lk = abs(q[s + k] - q[s + k - 1])
                lpv = abs(q[s + k - 1] - q[s + k - 2])
                if lpv > 0:
                    r.add_fib(cfg, lk / lpv, 0 if contr else 1,
                              f"{tag}{'ABCDE'[k - 1]}/{'ABCDE'[k - 2]}")
    return r


def ev_motive(cfg, q, L, x, sc, n, live, diag, ctx_q, confirmed):
    """インパルスとダイアゴナル。エリオットの鉄則をここで当てる。"""
    e = Eval(motive=True)
    L1 = L[1]
    c2 = n > 2 or (n == 2 and not live)
    c3 = n > 3 or (n == 3 and not live)
    c4 = n > 4 or (n == 4 and not live)
    overlap = False

    # 鉄則①：2波は1波の始点を割らない
    if n >= 2 and q[2] <= q[0] and (diag or cfg.rule_w2):
        e.ok = False
    # 3波は1波の終点を超える
    if e.ok and n >= 3 and q[3] <= q[1]:
        if c3:
            e.ok = False
        else:
            e.rule *= 0.75
    if e.ok and n >= 4:
        if q[4] <= q[2]:
            e.ok = False
        overlap = q[4] < q[1]
        # 鉄則③：4波は1波と重複しない（ダイアゴナルでは許容できる）
        if overlap and ((not diag and cfg.rule_w4) or (diag and not cfg.dia_overlap)):
            e.ok = False
    if e.ok and n >= 5:
        # 鉄則②：3波は最短にならない
        if cfg.rule_w3 or diag:
            by_len = cfg.w3_basis == "length"
            m1 = L1 if by_len else float(x[1] - x[0])
            m3 = L[3] if by_len else float(x[3] - x[2])
            m5 = L[5] if by_len else float(x[5] - x[4])
            if m3 < m1 and m3 < m5:
                e.ok = False
        # トランケーション（5波が3波の終点に届かない）
        eps = abs(q[3]) * cfg.trunc_eps_pct / 100.0
        if e.ok and q[5] <= q[3] + eps:
            if live:
                e.rule *= 0.85
            elif not cfg.trunc_on or (cfg.trunc_need_reversal and not confirmed):
                e.ok = False
            else:
                e.trunc = True
                e.rule *= 0.85

    if diag and e.ok:
        shape = ""
        if n >= 4:
            s13 = (q[3] - q[1]) / max(1, x[3] - x[1])
            s24 = (q[4] - q[2]) / max(1, x[4] - x[2])
            shape = "contracting" if s13 < s24 else "expanding"
        elif n >= 3:
            shape = "contracting" if L[3] < L1 else "expanding"
        if shape == "contracting":
            if (n >= 4 or c3) and L[3] >= L1:
                e.ok = False
            if n >= 4 and L[4] >= L[2]:
                e.ok = False
            if n >= 5 and L[5] >= L[3]:
                e.ok = False
        elif shape == "expanding":
            if c3 and L[3] <= L1:
                e.ok = False
            if c4 and L[4] <= L[2]:
                e.ok = False
            if n >= 5 and not live and L[5] <= L[3]:
                e.ok = False
        if cfg.dia_shapes != "both" and shape and shape != cfg.dia_shapes:
            if n == 3 and live:
                e.rule *= 0.8
            else:
                e.ok = False
        s1 = sc[0] if len(sc) >= 1 else 0
        typ = "leading"
        if cfg.fractal_on and cfg.depth >= 2 and s1 in (5, 3):
            typ = "leading" if s1 == 5 else "ending"
        elif ctx_q is not None:
            typ = "ending" if ctx_q < q[0] else "leading"
        if cfg.dia_types != "both" and typ != cfg.dia_types:
            e.ok = False
        e.sub = typ + "/" + (shape or "?")

    if e.ok:
        # フィボナッチ比率
        if c2:
            e.add_fib(cfg, L[2] / L1 if L1 else None, 0, "W2/W1")
        if c3:
            e.add_fib(cfg, L[3] / L1 if L1 else None, 2 if diag else 1, "W3/W1")
        if c4 and L[3]:
            e.add_fib(cfg, L[4] / L[3], 0, "W4/W3")
        if n >= 5 and not live and L1:
            e.add_fib(cfg, L[5] / L1, 2, "W5/W1")
        # ガイドライン（よくある形か）
        if not diag:
            if c2 and L1:
                e.add_guide(band(L[2] / L1, 0.382, 0.786))
            if c3 and L1:
                r3 = L[3] / L1
                e.add_guide(1.0 if r3 >= 1.5 else 0.8 if r3 >= 1.0 else 0.4)
            if c4 and L[3]:
                r4 = L[4] / L[3]
                e.add_guide(band(r4, 0.236, 0.5))
                # 交互の原則（2波が深ければ4波は浅い）
                e.add_guide(1.0 if (L[2] / L1 > 0.5) != (r4 > 0.5) else 0.65)
            if n >= 5 and not live:
                e.add_guide(1.0 if (L[3] >= L1 and L[3] >= L[5]) else 0.6)
        else:
            if c2 and L1:
                e.add_guide(band(L[2] / L1, 0.5, 0.886))
            if c4 and L[3]:
                e.add_guide(band(L[4] / L[3], 0.5, 0.886))
                e.add_guide(1.0 if overlap else 0.6)
        # 延伸（どの波が伸びたか）
        if cfg.ext_on:
            a3 = L[3] if n >= 3 else 0.0
            a5 = L[5] if n >= 5 else 0.0
            ew = 0
            if cfg.ext_w3 and n >= 3 and a3 >= cfg.ext_min * max(L1, a5):
                ew = 3
            elif cfg.ext_w5 and n >= 5 and a5 >= cfg.ext_min * max(L1, a3):
                ew = 5
            elif cfg.ext_w1 and c3 and L1 >= cfg.ext_min * max(a3, a5):
                ew = 1
            if ew == 0 and cfg.fractal_on and cfg.depth >= 2:
                # 副次波が9個なら延伸（5波が延伸すると内部が9波に見える）
                if cfg.ext_w3 and len(sc) >= 3 and sc[2] >= 9:
                    ew = 3
                elif cfg.ext_w5 and len(sc) >= 5 and sc[4] >= 9:
                    ew = 5
                elif cfg.ext_w1 and len(sc) >= 1 and sc[0] >= 9:
                    ew = 1
            e.ext_w = ew
    return e


def ev_wxy(cfg, q, x, sc, n, live, pt, d):
    """複合波 W-X-Y / W-X-Y-X-Z。修正波が連なった形。"""
    e = Eval()
    if n < 4:
        e.ok = False
        return e
    w = best_abc(cfg, q[0], q[1], q[2], q[3], 3, False, "W:")
    if not w.ok:
        e.ok = False
        return e
    e.absorb(w)
    w_type = w.sub
    w_net = q[3] - q[0]
    if w_net == 0:
        e.ok = False
        return e
    rX = (q[3] - q[4]) / w_net
    cX = n > 4 or not live
    if rX >= cfg.x_max:
        e.ok = False
    elif cX:
        e.add_fib(cfg, rX, 0, "X/W")
        e.add_guide(band(rX, 0.382, 0.786))
    for k in (1, 2, 3):
        _sub_add(e, cfg, sc, k, expect_abc(w_type, k), True)
    _sub_add(e, cfg, sc, 4, 3, cX)
    e.sub = f"W({w_type})-X"

    if e.ok and n >= 5:
        is_tri = pt == PT_WXYT
        y_len = 5 if is_tri else 3
        ny = min(n - 4, y_len)
        y_live = live and n - 4 <= y_len
        yb = q[6] if n >= 6 else None
        yc = q[7] if n >= 7 else None
        y = (ev_triangle(cfg, q, x, 4, ny, y_live, "Y:", d) if is_tri
             else best_abc(cfg, q[4], q[5], yb, yc, ny, y_live, "Y:"))
        if not y.ok:
            e.ok = False
            return e
        e.absorb(y)
        y_type = ("triangle:" + y.sub) if is_tri else y.sub
        for k in range(1, ny + 1):
            _sub_add(e, cfg, sc, 4 + k, 3 if is_tri else expect_abc(y_type, k),
                     k < ny or not y_live)
        if ny == y_len and not y_live and not is_tri:
            y_end = q[4 + ny]
            e.add_fib(cfg, (y_end - q[4]) / w_net, 2, "Y/W")
            e.add_guide(1.0 if y_end > q[3] else 0.6)
        e.sub += f"-Y({y_type})"

        if pt == PT_WXYZ:
            if n < 8:
                e.ok = False
                return e
            y_net = q[7] - q[4]
            if y_net == 0:
                e.ok = False
                return e
            rX2 = (q[7] - q[8]) / y_net
            cX2 = n > 8 or not live
            if rX2 >= cfg.x_max:
                e.ok = False
            elif cX2:
                e.add_fib(cfg, rX2, 0, "X2/Y")
                e.add_guide(band(rX2, 0.382, 0.786))
            _sub_add(e, cfg, sc, 8, 3, cX2)
            e.sub += "-X"
            if e.ok and n >= 9:
                nz = min(n - 8, 3)
                zb = q[10] if n >= 10 else None
                zc = q[11] if n >= 11 else None
                zr = best_abc(cfg, q[8], q[9], zb, zc, nz, live, "Z:")
                if not zr.ok:
                    e.ok = False
                    return e
                e.absorb(zr)
                for k in range(1, nz + 1):
                    _sub_add(e, cfg, sc, 8 + k, expect_abc(zr.sub, k), k < nz or not live)
                if nz == 3 and not live:
                    e.add_fib(cfg, (q[11] - q[8]) / y_net, 2, "Z/Y")
                e.sub += f"-Z({zr.sub})"
    return e


def line_state(pt, p, x, n, live, d, bar, close):
    """ラインの状態。1=トレンドライン割れ（完了確認） / 2=チャネル突破（加速）。"""
    if pt in (PT_IMP, PT_DIA):
        if live and n == 3:
            sl = (p[2] - p[0]) / max(1, x[2] - x[0])
            yv = p[1] + sl * (bar - x[1])
            return 2 if d * (close - yv) > 0 else 0
        if live and n == 5:
            sl = (p[4] - p[2]) / max(1, x[4] - x[2])
            yv = p[3] + sl * (bar - x[3])
            return 2 if d * (close - yv) > 0 else 0
        if not live and n == 5:
            sl = (p[4] - p[2]) / max(1, x[4] - x[2])
            yv = p[2] + sl * (bar - x[2])
            return 1 if d * (close - yv) < 0 else 0
    elif pt in (PT_ZZ, PT_FLAT) and not live and n == 3:
        sl = (p[2] - p[0]) / max(1, x[2] - x[0])
        yv = p[0] + sl * (bar - x[0])
        return 1 if d * (close - yv) < 0 else 0
    elif pt == PT_TRI and not live and n == 5:
        sl = (p[4] - p[2]) / max(1, x[4] - x[2])
        yv = p[2] + sl * (bar - x[2])
        return 1 if d * (close - yv) < 0 else 0
    return 0


def fib_live(cfg, pt, q, L, n, live, d):
    """進行中の波が、いまどの比率にいるか。到達/接近と次の目標値を出す。"""
    r = ref = base_q = None
    kind = 0
    sign_q = 1.0
    if live and n >= 2:
        if pt in (PT_IMP, PT_DIA):
            if n in (2, 4):
                ref, kind, sign_q = L[n - 1], 0, -1.0
            else:
                ref = L[1]
                kind = 1 if (n == 3 and pt == PT_IMP) else 2
                sign_q = 1.0
            r = L[n] / ref if ref else None
            base_q = q[n - 1]
        elif pt in (PT_ZZ, PT_FLAT):
            ref = L[1]
            r = L[n] / ref if ref else None
            kind = (0 if pt == PT_ZZ else 2) if n == 2 else 2
            sign_q = -1.0 if n == 2 else 1.0
            base_q = q[n - 1]
        elif pt == PT_TRI:
            ref = L[n - 1]
            r = L[n] / ref if ref else None
            kind = 0 if q[3] < q[1] else 1
            sign_q = 1.0 if n % 2 == 1 else -1.0
            base_q = q[n - 1]
        elif n >= 4:
            seg_s = 8 if (pt == PT_WXYZ and n >= 8) else 4
            prev_net = (q[7] - q[4]) if seg_s == 8 else (q[3] - q[0])
            kk = n - seg_s
            if kk <= 0:
                ref, kind, sign_q = prev_net, 0, -1.0
                r = L[n] / ref if ref else None
                base_q = q[n - 1]
            elif pt == PT_WXYT and kk >= 2:
                ref, kind = L[n - 1], 0
                r = L[n] / ref if ref else None
                sign_q = 1.0 if kk % 2 == 1 else -1.0
                base_q = q[n - 1]
            elif kk % 2 == 1:
                ref, kind, sign_q = prev_net, 2, 1.0
                r = (q[n] - q[seg_s]) / ref if ref else None
                base_q = q[seg_s]
            else:
                ref, kind, sign_q = L[n - 1], 0, -1.0
                r = L[n] / ref if ref else None
                base_q = q[n - 1]

    near_f = None
    hit = near = False
    target = None
    if r is not None and r > 0 and ref is not None and ref > 0:
        lst = cfg.ratios(kind)
        f0, dv = nearest(lst, r)
        near_f = f0
        if f0 is not None:
            hit = dv <= cfg.fib_tol
            near = (not hit) and dv <= 2.0 * cfg.fib_tol
        nxt = None
        for f in lst:
            if f > r and (nxt is None or f < nxt):
                nxt = f
        if nxt is not None and base_q is not None:
            target = d * (base_q + sign_q * nxt * ref)
    fbase = None if base_q is None else d * base_q
    return {"ratio": r, "fib": near_f, "hit": hit, "near": near, "target": target,
            "base": fbase, "sign": d * sign_q, "ref": ref, "kind": kind}


# ── 候補 ─────────────────────────────────────────────────────────────────
@dataclass
class Cand:
    pt: int
    pattern: str
    sub: str
    motive: bool
    dir: int
    status: int
    active: str                 # いまの波のラベル（1-5 / A-E / W-Z）
    active_code: int
    active_sub: str             # 内部の小さい波のラベル（a,b など）
    pos: str                    # 副次波の位置（(iii) など）
    score: float
    fib_score: float
    prices: list = field(default_factory=list)
    idx: list = field(default_factory=list)
    dates: list = field(default_factory=list)
    labels: list = field(default_factory=list)
    ext_w: int = 0
    trunc: bool = False
    fib_txt: str = ""
    sub_txt: str = ""
    line_state: int = 0
    live: bool = False
    live_fib: dict = field(default_factory=dict)

    @property
    def pattern_jp(self):
        return PATTERN_JP.get(self.pattern, self.pattern)

    # 画面表示用。テンプレートから直に使えるようにしておく。
    @property
    def sub_jp(self):
        return sub_jp(self.sub)

    @property
    def dir_mark(self):
        return "↑" if self.dir > 0 else "↓"

    @property
    def status_jp(self):
        return STATUS_JP.get(self.status, "")

    @property
    def line_jp(self):
        return {1: "トレンドライン割れ", 2: "チャネル突破"}.get(self.line_state, "")

    @property
    def fib_jp(self):
        if self.live_fib.get("hit"):
            return "到達"
        return "接近" if self.live_fib.get("near") else ""

    @property
    def next_target(self):
        t = self.live_fib.get("target")
        return None if t is None else round(t, 2)

    def summary(self):
        arrow = "↑" if self.dir > 0 else "↓"
        sub = f"({self.active_sub})" if self.active_sub else ""
        return (f"{self.pattern_jp}{('[' + self.sub_jp + ']') if self.sub else ''}"
                f" {arrow} 波{self.active}{sub}{self.pos}"
                f" {STATUS_JP.get(self.status, '')} • {self.score:.2f}")

    def row(self):
        """表の1行（スクリーニング結果用）。"""
        return {
            "パターン": self.pattern_jp, "型": self.sub_jp, "型(英)": self.sub,
            "方向": "↑" if self.dir > 0 else "↓",
            "波": self.active + (f"({self.active_sub})" if self.active_sub else ""),
            "位置": self.pos, "状態": STATUS_JP.get(self.status, ""),
            "スコア": round(self.score, 3), "比率スコア": round(self.fib_score, 3),
            "延伸": f"{self.ext_w}波" if self.ext_w else "",
            "トランケーション": "あり" if self.trunc else "",
            "ライン": {1: "トレンドライン割れ", 2: "チャネル突破"}.get(self.line_state, ""),
            "フィボ到達": "到達" if self.live_fib.get("hit") else
                        "接近" if self.live_fib.get("near") else "",
            "次の目標": (round(self.live_fib["target"], 2)
                      if self.live_fib.get("target") is not None else None),
            "副次波": self.sub_txt, "比率": self.fib_txt.strip(),
            "開始日": self.dates[0] if self.dates else "",
            "最終日": self.dates[-1] if self.dates else "",
        }


def _sub_txt(sc, n, live):
    m = min(n, len(sc))
    if m <= 0:
        return ""
    parts = [str(sc[k]) for k in range(m)]
    return "-".join(parts) + ("…" if live else "")


def evaluate(cfg, pt, pivots, sc, live, ctx_price, post_hi, post_lo,
             parent_dir, bar, close):
    """1つの候補を評価して Cand を返す。条件を満たさなければ None。"""
    n = len(pivots) - 1
    if n < 1:
        return None
    p = [pv.price for pv in pivots]
    x = [pv.index for pv in pivots]
    d = 1.0 if p[1] > p[0] else -1.0
    q = [d * v for v in p]
    L = [0.0]
    ok_alt = True
    for k in range(1, n + 1):
        dl = q[k] - q[k - 1]
        up_leg = k % 2 == 1
        if (up_leg and dl <= 0) or (not up_leg and dl >= 0):
            ok_alt = False          # 波が交互に進んでいない＝候補にならない
        L.append(abs(dl))
    if not ok_alt:
        return None

    post_hi_q = None if post_hi is None else (post_hi if d > 0 else -post_lo)
    post_lo_q = None if post_lo is None else (post_lo if d > 0 else -post_hi)
    confirmed = (not live) and post_lo_q is not None and post_lo_q < q[n - 1]
    exceeded = (not live) and post_hi_q is not None and post_hi_q > q[n]
    if exceeded:
        return None                 # 完成後に終点を超えた＝その数え方は壊れている

    ctx_q = None if ctx_price is None else d * ctx_price
    if pt in (PT_IMP, PT_DIA):
        e = ev_motive(cfg, q, L, x, sc, n, live, pt == PT_DIA, ctx_q, confirmed)
    elif pt == PT_ZZ:
        e = ev_zigzag(cfg, q[0], q[1], q[2] if n >= 2 else None,
                      q[3] if n >= 3 else None, n, live)
    elif pt == PT_FLAT:
        e = ev_flat(cfg, q[0], q[1], q[2] if n >= 2 else None,
                    q[3] if n >= 3 else None, n, live)
    elif pt == PT_TRI:
        e = ev_triangle(cfg, q, x, 0, n, live, "", d)
    else:
        e = ev_wxy(cfg, q, x, sc, n, live, pt, d)

    if e.ok and cfg.fib_on and cfg.fib_mode == "hard_filter" and e.fib_fail:
        e.ok = False
    if not e.ok:
        return None

    if pt <= PT_TRI:
        for k in range(1, n + 1):
            _sub_add(e, cfg, sc, k, 3 if pt == PT_TRI else expect_inner(pt, k, e.sub),
                     k < n or not live)

    all_lbl = LABELS.get(pt, ("-", "1"))
    lb = list(all_lbl[:n + 1])
    last = lb[n] if len(lb) > n else "-"
    active, active_sub = last, ""
    if WAVE_CODE.get(last, 0) == 0:
        active, active_sub = "", last
        for k in range(n + 1, len(all_lbl)):
            if not active and WAVE_CODE.get(all_lbl[k], 0) > 0:
                active = all_lbl[k]
                break

    status = ST_PROG if live else (ST_CONF if confirmed else ST_JUST)
    pos = ""
    if live and cfg.fractal_on and cfg.depth >= 2 and len(sc) >= n:
        cnt_l = sc[n - 1]
        ex_l = expect_inner(pt, n, e.sub) if pt < PT_TRI else 3
        pos = "(" + (ROMAN.get(cnt_l, str(cnt_l)) if ex_l == 5
                     else LETTER.get(cnt_l, "x" + str(cnt_l))) + ")"
    ln = line_state(pt, p, x, n, live, d, bar, close) if cfg.use_channel else 0
    lf = fib_live(cfg, pt, q, L, n, live, d)

    # ── 採点 ──
    fib_s = e.fib_sum / e.fib_n if e.fib_n else 0.5
    g_s = e.g_sum / e.g_n if e.g_n else 0.6
    s_s = e.s_sum / e.s_n if e.s_n else 0.5
    wF = 0.25 if cfg.fib_on else 0.0
    wS = 0.20 if (cfg.fractal_on and cfg.depth >= 2) else 0.0
    base = (0.30 * e.rule + wF * fib_s + 0.25 * g_s + wS * s_s) / (0.55 + wF + wS)
    tot = TOTAL_LEGS.get(pt, 5)
    done_legs = (n - 0.5) if live else n
    compl = 0.85 + 0.15 * min(1.0, done_legs / tot)
    tdir = int(d) if e.motive else -int(d)
    ctx_s = 0.6 if not parent_dir else (1.0 if (parent_dir > 0) == (tdir > 0) else 0.35)
    ctx_f = (0.85 + 0.15 * ctx_s) if cfg.fractal_on else 1.0
    score = max(0.0, min(1.0, base * PRIOR.get(pt, 0.8) * compl * ctx_f))

    return Cand(
        pt=pt, pattern=PATTERN_NAME.get(pt, "?"), sub=e.sub, motive=e.motive,
        dir=int(d), status=status, active=active, active_code=WAVE_CODE.get(active, 0),
        active_sub=active_sub, pos=pos, score=score, fib_score=fib_s,
        prices=p, idx=x, dates=[pv.date for pv in pivots], labels=lb,
        ext_w=e.ext_w, trunc=e.trunc, fib_txt=e.fib_txt,
        sub_txt=_sub_txt(sc, n, live), line_state=ln, live=live, live_fib=lf)


# 進行中として試す（パターン, 脚数）の組。Pine版の lpt/llg と同じ。
LIVE_TRIES = (
    (PT_IMP, 2), (PT_IMP, 3), (PT_IMP, 4), (PT_IMP, 5),
    (PT_DIA, 3), (PT_DIA, 4), (PT_DIA, 5),
    (PT_ZZ, 2), (PT_ZZ, 3),
    (PT_FLAT, 2), (PT_FLAT, 3),
    (PT_TRI, 3), (PT_TRI, 4), (PT_TRI, 5),
    (PT_WXY, 4), (PT_WXY, 5), (PT_WXY, 6), (PT_WXY, 7),
    (PT_WXYT, 7), (PT_WXYT, 8), (PT_WXYT, 9),
    (PT_WXYZ, 8), (PT_WXYZ, 9), (PT_WXYZ, 10), (PT_WXYZ, 11),
)
# 完成形として試す組
DONE_TRIES = ((PT_IMP, 5), (PT_DIA, 5), (PT_ZZ, 3), (PT_FLAT, 3), (PT_TRI, 5),
              (PT_WXY, 7), (PT_WXYT, 9), (PT_WXYZ, 11))


def build(cfg, pivots, live_pivot, sub_pivots, parent_dir, bar, close):
    """ピボット列から候補を並べる。スコアの高い順。

    進行中（最後の脚が未確定）と、直近で完成した形の両方を見る。
    """
    out: list[Cand] = []
    if len(pivots) < 2:
        return out

    w = min(len(pivots), 16)
    cp = pivots[len(pivots) - w:]
    lp = list(cp) + ([live_pivot] if live_pivot is not None else [])
    m = len(lp)

    # 各脚の副次波の数
    wsc = [0] * max(0, m - 1)
    if cfg.fractal_on and cfg.depth >= 2 and sub_pivots:
        for j in range(m - 1):
            xe = (bar + 1) if j == m - 2 else lp[j + 1].index
            wsc[j] = sub_count(sub_pivots, lp[j].index, xe)

    # 進行中
    if live_pivot is not None:
        for pt, lg in LIVE_TRIES:
            if not cfg.pattern_on(pt) or lg + 1 > m:
                continue
            s = m - 1 - lg
            c = evaluate(cfg, pt, lp[s:m], wsc[s:m - 1], True,
                         lp[s - 2].price if s >= 2 else None, None, None,
                         parent_dir, bar, close)
            if c is not None:
                out.append(c)

    # 完成形（最後のピボットで終わる形と、その1つ前で終わる形）
    best_mot = best_cor = None
    for off in (0, 1):
        e_i = w - 1 - off
        if e_i < 0:
            continue
        for pt, lg in DONE_TRIES:
            if not cfg.pattern_on(pt):
                continue
            s = e_i - lg
            if s < 0:
                continue
            p_hi = p_lo = None
            for k in range(e_i + 1, m):
                v = lp[k].price
                p_hi = v if p_hi is None else max(p_hi, v)
                p_lo = v if p_lo is None else min(p_lo, v)
            c = evaluate(cfg, pt, cp[s:e_i + 1], wsc[s:e_i], False,
                         cp[s - 2].price if s >= 2 else None, p_hi, p_lo,
                         parent_dir, bar, close)
            if c is not None:
                out.append(c)
                if off == 0:
                    if c.motive and (best_mot is None or c.score > best_mot.score):
                        best_mot = c
                    elif not c.motive and (best_cor is None or c.score > best_cor.score):
                        best_cor = c

    # 派生：推進が終わったらA波、修正が終わったら1波が始まっているとみる
    if live_pivot is not None and m >= 2:
        p2 = lp[m - 2:m]
        s2 = wsc[m - 2:m - 1]
        if best_mot is not None and cfg.use_zigzag:
            out.append(_derived(cfg, PT_POSTA, p2, s2, best_mot))
        if best_cor is not None and cfg.use_impulse:
            out.append(_derived(cfg, PT_POST1, p2, s2, best_cor))

    out.sort(key=lambda c: c.score, reverse=True)
    return out[:cfg.max_cand]


def _derived(cfg, pt, pivots, sc, prev):
    """完成した波の次に始まった脚を、新しい波の1波目／A波とみる候補。"""
    p = [pv.price for pv in pivots]
    d = 1.0 if p[1] > p[0] else -1.0
    is_a = pt == PT_POSTA
    prev_net = abs(prev.prices[-1] - prev.prices[0])
    lv = abs(p[1] - p[0])
    r = (lv / prev_net) if prev_net > 0 else None
    lst = cfg.fib_ret if is_a else cfg.fib_uni
    near_f = None
    hit = near = False
    target = None
    if r is not None and r > 0:
        f0, dv = nearest(lst, r)
        near_f = f0
        if f0 is not None:
            hit = dv <= cfg.fib_tol
            near = (not hit) and dv <= 2.0 * cfg.fib_tol
        nxt = None
        for f in lst:
            if f > r and (nxt is None or f < nxt):
                nxt = f
        if nxt is not None:
            target = p[0] + d * nxt * prev_net
    pos = ""
    if cfg.fractal_on and cfg.depth >= 2 and sc:
        pos = "(" + (LETTER.get(sc[0], "x") if is_a else ROMAN.get(sc[0], str(sc[0]))) + ")"
    lab = "A" if is_a else "1"
    return Cand(
        pt=pt, pattern=PATTERN_NAME[pt], sub="推進完了後のA" if is_a else "修正完了後の1",
        motive=not is_a, dir=int(d), status=ST_PROG, active=lab,
        active_code=WAVE_CODE[lab], active_sub="", pos=pos,
        score=prev.score * 0.8, fib_score=0.5, prices=p,
        idx=[pv.index for pv in pivots], dates=[pv.date for pv in pivots],
        labels=["-", lab], ext_w=0, trunc=False, fib_txt="",
        sub_txt=_sub_txt(sc, 1, True), line_state=0, live=True,
        live_fib={"ratio": r, "fib": near_f, "hit": hit, "near": near,
                  "target": target, "base": p[0], "sign": d, "ref": prev_net,
                  "kind": 0 if is_a else 2})


# ── まとめて分析 ─────────────────────────────────────────────────────────
def _clean(rows):
    """日足の行を、使える形だけに整える（古い順・OHLCがそろっているもの）。"""
    out = []
    for r in rows:
        try:
            o = float(r.get("open") if r.get("open") is not None else r["close"])
            h = float(r.get("high") if r.get("high") is not None else r["close"])
            lo = float(r.get("low") if r.get("low") is not None else r["close"])
            c = float(r["close"])
        except (TypeError, ValueError, KeyError):
            continue
        if not all(math.isfinite(v) and v > 0 for v in (o, h, lo, c)):
            continue
        if h < lo:
            h, lo = lo, h                 # 高安が逆の行は入れ替えて使う（捨てない）
        out.append({"date": str(r.get("date", "")), "open": o, "high": h,
                    "low": lo, "close": c})
    out.sort(key=lambda r: r["date"])
    return out


def analyze(rows, cfg=None):
    """日足から、いちばん有力な波動カウントと候補一覧を出す。

    rows: [{date, open, high, low, close}]（順不同でよい。日付で並べ直す）
    戻り値:
      {"pivots": n, "dow": …, "dow_name": …, "parent": …, "best": Cand|None,
       "candidates": [Cand…], "threshold": %, "bars": n}
    """
    cfg = cfg or Config()
    data = _clean(rows)
    if len(data) < 10:
        return {"pivots": 0, "dow": None, "dow_name": "", "parent": None,
                "best": None, "candidates": [], "bars": len(data),
                "threshold": cfg.threshold_pct, "error": "日足が足りません（10本以上）"}

    bar = len(data) - 1
    close = data[-1]["close"]
    if cfg.method == "atr":
        atr = _atr(data, cfg.atr_len)
        amt = (atr or 0) * cfg.atr_mult
        main = zigzag(data, None, amt, cfg.basis)
        sub = zigzag(data, None, amt * cfg.sub_mult, cfg.basis) \
            if (cfg.fractal_on and cfg.depth >= 2) else ([], None, 0)
        par = zigzag(data, None, amt * cfg.parent_mult, cfg.basis)
    else:
        pct = cfg.threshold_pct / 100.0
        main = zigzag(data, pct, None, cfg.basis)
        sub = zigzag(data, pct * cfg.sub_mult, None, cfg.basis) \
            if (cfg.fractal_on and cfg.depth >= 2) else ([], None, 0)
        par = zigzag(data, pct * cfg.parent_mult, None, cfg.basis)

    pivots, live_pivot, _ = main
    sub_pivots = sub[0]
    dow = dow_state(pivots, close)
    parent = dow_state(par[0], close)
    parent_dir = 0 if parent is None else (1 if parent > 0 else -1 if parent < 0 else 0)

    cands = build(cfg, pivots, live_pivot, sub_pivots, parent_dir, bar, close)
    return {"pivots": len(pivots), "sub_pivots": len(sub_pivots),
            "dow": dow, "dow_name": DOW_NAME.get(dow, "—"),
            "dow_jp": DOW_JP.get(dow, "—"),
            "parent": parent, "parent_name": DOW_NAME.get(parent, "—"),
            "parent_jp": DOW_JP.get(parent, "—"),
            "best": cands[0] if cands else None, "candidates": cands,
            "bars": len(data), "threshold": cfg.threshold_pct,
            "last_date": data[-1]["date"], "last_close": close}


# ── スクリーナーの条件照合 ───────────────────────────────────────────────
@dataclass
class Query:
    """銘柄を絞る条件。Pine版の⑪スクリーナー条件と同じ項目。"""

    logic: str = "AND"              # AND / OR
    wave: str = ""                  # "3" / "3,5" / "A,C"（空＝条件なし）
    status: str = "ANY"             # ANY / IN_PROGRESS / JUST_COMPLETED / CONFIRMED
    min_score: float | None = None
    pattern: str = "ANY"            # ANY / impulse / … / motive / corrective
    sub: str = "ANY"                # leading / contracting / running など（部分一致）
    direction: str = "ANY"          # ANY / UP / DOWN
    extension: str = "ANY"          # ANY / あり / なし / 1 / 3 / 5
    truncation: str = "ANY"         # ANY / あり / なし
    dow: str = "ANY"                # ANY / UPTREND / DOWNTREND / RANGE / REVERSAL / TREND
    fib: str = "ANY"                # ANY / 到達 / 接近 / 到達or接近
    line: str = "ANY"              # ANY / トレンドライン割れ / チャネル突破 / いずれか


def _label_in(label, spec):
    if not spec:
        return True
    want = {s.strip().upper() for s in str(spec).split(",") if s.strip()}
    return (label or "").upper() in want


def _dow_match(dow, want):
    if dow is None:
        return False
    return {"UPTREND": dow == 1, "DOWNTREND": dow == -1, "RANGE": dow == 0,
            "REVERSAL": abs(dow) == 2, "TREND": abs(dow) == 1}.get(want, True)


def match(cand, dow, q: Query):
    """候補が条件に合うか。条件が1つも有効でなければ全部通す。"""
    if cand is None:
        return False
    on = ok = 0
    if q.wave:
        on += 1
        ok += 1 if _label_in(cand.active, q.wave) else 0
    if q.status != "ANY":
        on += 1
        ok += 1 if STATUS_EN.get(cand.status) == q.status else 0
    if q.min_score is not None:
        on += 1
        ok += 1 if cand.score >= q.min_score else 0
    if q.pattern != "ANY":
        on += 1
        hit = (cand.motive if q.pattern == "motive"
               else (not cand.motive) if q.pattern == "corrective"
               else cand.pattern == q.pattern)
        ok += 1 if hit else 0
    if q.sub != "ANY":
        on += 1
        ok += 1 if q.sub in (cand.sub or "") else 0
    if q.direction != "ANY":
        on += 1
        ok += 1 if ((q.direction == "UP" and cand.dir == 1)
                    or (q.direction == "DOWN" and cand.dir == -1)) else 0
    if q.extension != "ANY":
        on += 1
        hit = (cand.ext_w > 0 if q.extension == "あり"
               else cand.ext_w == 0 if q.extension == "なし"
               else str(cand.ext_w) == q.extension)
        ok += 1 if hit else 0
    if q.truncation != "ANY":
        on += 1
        ok += 1 if (q.truncation == "あり") == cand.trunc else 0
    if q.dow != "ANY":
        on += 1
        ok += 1 if _dow_match(dow, q.dow) else 0
    if q.fib != "ANY":
        on += 1
        lf = cand.live_fib or {}
        hit = (lf.get("hit") if q.fib == "到達"
               else lf.get("near") if q.fib == "接近"
               else (lf.get("hit") or lf.get("near")))
        ok += 1 if hit else 0
    if q.line != "ANY":
        on += 1
        hit = (cand.line_state == 1 if q.line == "トレンドライン割れ"
               else cand.line_state == 2 if q.line == "チャネル突破"
               else cand.line_state > 0)
        ok += 1 if hit else 0
    if on == 0:
        return True
    return ok == on if q.logic == "AND" else ok > 0


def match_first(cands, dow, q: Query):
    """スコアの高い順に見て、最初に条件に合う候補を返す。"""
    for c in cands:
        if match(c, dow, q):
            return c
    return None


# ── 先行きの傾き ─────────────────────────────────────────────────────────
def forecast_bias(best, dow):
    """波動の状態から、上下どちらに傾いているかを 0.1〜0.95 で出す。

    Pine版 f_drawForecast のバイアス計算部分。ローソクは描かず数値だけ返す。
    「3波進行中なら上、トランケーションなら反転」という経験則の数値化で、
    当たると保証されたものではない。
    """
    bull = bear = 0.5
    if best is not None:
        if best.motive and best.dir > 0:
            bull = {"3": 0.85, "1": 0.7, "5": 0.6}.get(best.active, 0.65)
            bear = 1.0 - bull
        elif best.motive and best.dir < 0:
            bear = {"3": 0.85, "1": 0.7, "5": 0.6}.get(best.active, 0.65)
            bull = 1.0 - bear
        else:
            bull = bear = 0.45
        lf = best.live_fib or {}
        if lf.get("hit"):                      # 比率に到達＝反転圧力
            if best.dir > 0:
                bull, bear = bull * 0.7, bear * 1.3
            else:
                bear, bull = bear * 0.7, bull * 1.3
        elif lf.get("near"):
            if best.dir > 0:
                bull, bear = bull * 0.9, bear * 1.1
            else:
                bear, bull = bear * 0.9, bull * 1.1
        if best.trunc:                         # 切り詰め＝勢いが落ちている
            if best.dir > 0:
                bull, bear = bull * 0.5, bear * 1.5
            else:
                bear, bull = bear * 0.5, bull * 1.5
        if best.line_state == 1:               # トレンドライン割れ
            if best.dir > 0:
                bull, bear = bull * 0.6, bear * 1.4
            else:
                bear, bull = bear * 0.6, bull * 1.4
        elif best.line_state == 2:             # チャネル突破＝加速
            if best.dir > 0:
                bull, bear = bull * 1.3, bear * 0.7
            else:
                bear, bull = bear * 1.3, bull * 0.7
    if dow is not None:
        if dow == 1:
            bull *= 1.1
        elif dow == -1:
            bear *= 1.1
        if abs(dow) == 2:
            if dow == 2:
                bull *= 1.3
            else:
                bear *= 1.3
    bull = max(0.1, min(0.95, bull))
    bear = max(0.1, min(0.95, bear))
    return {"bull": round(bull, 3), "bear": round(bear, 3),
            "lean": "↑優勢" if bull > bear + 0.05 else
                    "↓優勢" if bear > bull + 0.05 else "均衡"}


# ── 全銘柄のスクリーニング ───────────────────────────────────────────────
def scan(by_code, cfg=None, query=None, min_bars=60, limit=None):
    """銘柄ごとに分析して、条件に合うものを並べる。

    by_code: {証券コード: [日足の行…]}
    query  : None なら全部出す（条件なし）
    戻り値 : (結果の行, 内訳)
    """
    cfg = cfg or Config()
    rows, stat = [], {"対象": 0, "本数不足": 0, "候補なし": 0, "一致": 0}
    for code, data in by_code.items():
        if len(data) < min_bars:
            stat["本数不足"] += 1
            continue
        stat["対象"] += 1
        r = analyze(data, cfg)
        cands = r["candidates"]
        if not cands:
            stat["候補なし"] += 1
            continue
        hit = match_first(cands, r["dow"], query) if query else cands[0]
        if hit is None:
            continue
        stat["一致"] += 1
        bias = forecast_bias(hit, r["dow"])
        rows.append({"証券コード": str(code), **hit.row(),
                     "ダウ": DOW_JP.get(r["dow"], "—"),
                     "上位足": DOW_JP.get(r["parent"], "—"),
                     "上位足と整合": "✓" if (r["parent"] and
                                        ((hit.dir > 0) == (r["parent"] > 0))
                                        == hit.motive) else "",
                     "傾き": bias["lean"], "強気度": bias["bull"],
                     "弱気度": bias["bear"], "ピボット数": r["pivots"],
                     "日足本数": r["bars"], "最終終値": r["last_close"],
                     "候補数": len(cands),
                     "次候補": cands[1].summary() if len(cands) > 1 else ""})
    rows.sort(key=lambda x: x.get("スコア") or 0, reverse=True)
    if limit:
        rows = rows[:limit]
    return rows, stat


def config_from_opts(opts):
    """画面やジョブのオプションから Config を作る（未指定は既定のまま）。"""
    cfg = Config()
    amap = {
        "ew_threshold": ("threshold_pct", float), "ew_basis": ("basis", str),
        "ew_method": ("method", str), "ew_atr_len": ("atr_len", int),
        "ew_atr_mult": ("atr_mult", float), "ew_fib_tol": ("fib_tol", float),
        "ew_fib_mode": ("fib_mode", str), "ew_depth": ("depth", int),
        "ew_sub_mult": ("sub_mult", float), "ew_parent_mult": ("parent_mult", float),
        "ew_ext_min": ("ext_min", float), "ew_max_cand": ("max_cand", int),
        "ew_zz_b_max": ("zz_b_max", float), "ew_flat_b_max": ("flat_b_max", float),
        "ew_w3_basis": ("w3_basis", str), "ew_dia_types": ("dia_types", str),
        "ew_dia_shapes": ("dia_shapes", str),
    }
    bools = {"ew_rule_w2": "rule_w2", "ew_rule_w3": "rule_w3", "ew_rule_w4": "rule_w4",
             "ew_fractal": "fractal_on", "ew_fib_on": "fib_on", "ew_ext_on": "ext_on",
             "ew_trunc_on": "trunc_on", "ew_impulse": "use_impulse",
             "ew_diagonal": "use_diagonal", "ew_zigzag": "use_zigzag",
             "ew_flat": "use_flat", "ew_triangle": "use_triangle",
             "ew_wxy": "use_wxy", "ew_channel": "use_channel"}
    for key, (attr, cast) in amap.items():
        if (opts or {}).get(key) not in (None, ""):
            try:
                setattr(cfg, attr, cast(opts[key]))
            except (TypeError, ValueError):
                pass
    for key, attr in bools.items():
        if key in (opts or {}):
            v = opts[key]
            setattr(cfg, attr, not (v is False or str(v).lower() in
                                    ("false", "0", "no", "off")))
    return cfg


def query_from_opts(opts):
    """オプションから Query を作る。何も指定が無ければ None（＝条件なし）。"""
    o = opts or {}
    q = Query(
        logic=str(o.get("ew_logic") or "AND").upper(),
        wave=str(o.get("ew_wave") or ""),
        status=str(o.get("ew_status") or "ANY"),
        pattern=str(o.get("ew_pattern") or "ANY"),
        sub=str(o.get("ew_sub") or "ANY"),
        direction=str(o.get("ew_dir") or "ANY"),
        extension=str(o.get("ew_ext") or "ANY"),
        truncation=str(o.get("ew_trunc") or "ANY"),
        dow=str(o.get("ew_dow") or "ANY"),
        fib=str(o.get("ew_fib") or "ANY"),
        line=str(o.get("ew_line") or "ANY"),
    )
    if o.get("ew_min_score") not in (None, ""):
        try:
            q.min_score = float(o["ew_min_score"])
        except (TypeError, ValueError):
            pass
    on = (q.wave or q.status != "ANY" or q.min_score is not None
          or q.pattern != "ANY" or q.sub != "ANY" or q.direction != "ANY"
          or q.extension != "ANY" or q.truncation != "ANY" or q.dow != "ANY"
          or q.fib != "ANY" or q.line != "ANY")
    return q if on else None


def fetch_ewscan(job):
    """モード「エリオット波動スキャン」。保存済みの日足だけを使う（通信しない）。"""
    import collections

    import pandas as pd

    from . import store

    opts = getattr(job, "opts", {}) or {}
    cfg = config_from_opts(opts)
    query = query_from_opts(opts)
    min_bars = int(opts.get("ew_min_bars") or 60)

    codes = [c for c in (getattr(job, "tickers", None) or []) if str(c).strip()]
    job.log("info", "保存済みの日足からエリオット波動を判定します（通信しません）"
                    f"／閾値 {cfg.threshold_pct}%・{'高安' if cfg.basis == 'hl' else '終値'}基準"
                    f"・最低 {min_bars}本")
    variants = None
    if codes:
        variants = list(dict.fromkeys([str(c) for c in codes]
                                      + [str(c) + ".T" for c in codes]))
        job.log("info", f"対象 {len(codes)}銘柄を指定（未指定なら全銘柄）")

    by = collections.defaultdict(list)
    for r in store.fetch_prices(variants):
        by[str(r["code"]).removesuffix(".T")].append(r)
    if not by:
        job.log("warn", "日足が保存されていません。先に株価を取得してください")
        return {"エリオット波動": pd.DataFrame([{"結果": "日足なし"}])}

    job.total = len(by)
    job.done = 0
    if query:
        job.log("info", f"条件：{query.logic}／波={query.wave or 'ANY'}"
                        f"／状態={query.status}／最低スコア={query.min_score}"
                        f"／パターン={query.pattern}／方向={query.direction}")

    rows, stat = scan(by, cfg, query, min_bars=min_bars)
    job.done = job.total
    job.rows = len(rows)
    job.log("info", f"銘柄 {len(by)}／判定 {stat['対象']}／本数不足 {stat['本数不足']}"
                    f"／候補なし {stat['候補なし']}")
    if not rows:
        job.log("warn", "条件に合う銘柄がありませんでした")
        return {"エリオット波動": pd.DataFrame(
            [{"結果": "一致なし", **{k: v for k, v in stat.items()}}])}

    job.log("success", f"エリオット波動：{len(rows)}銘柄が条件に一致しました")
    top = rows[:5]
    for r in top:
        job.log("info", f"  {r['証券コード']} {r['パターン']}{r['方向']} 波{r['波']}"
                        f" {r['状態']} スコア{r['スコア']} {r['傾き']}")
    out = {"エリオット波動": pd.DataFrame(rows)}
    out["エリオット波動_内訳"] = pd.DataFrame([stat])
    return out
