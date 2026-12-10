"""呼値の単位（ティックサイズ）と、ストップ値段の丸め。

東証の公式表（https://www.jpx.co.jp/equities/trading/domestic/07.html）。
呼値の単位は「値段の水準」と「銘柄の区分」で決まり、区分は3つある。

  ・TOPIX500構成銘柄（TOPIX100 ＝ Core30＋Large70、および TOPIX Mid400）
  ・売買単位が1口のETF等（ETF・ETN・レバレッジ商品）
  ・その他の銘柄

**なぜ要るか。** 制限値幅を拡大したときのストップ値段は、基準値段＋値幅を
そのまま使うのではなく、呼値の単位に合わせる必要がある。
東証マーケットニュースの実例で検算すると、区分の違いがそのまま出ている。

  3441  基準2,027＋2,000 = 4,027 → 告示 4,030
        TOPIXに無い＝その他の銘柄。4,027は「5,000円以下」帯で5円刻み → 切り上げ
  7133  基準2,041＋2,000 = 4,041 → 告示 4,045
        同じく その他の銘柄で5円刻み → 切り上げ
  4516  基準5,023＋4,000 = 9,023 → 告示 9,023（丸めない）
        日本新薬は TOPIX Mid400。「10,000円以下」帯は1円刻みなので丸め不要

区分が分からないまま一律に丸めると、4516 を 9,030 にしてしまって逆に悪くなる。
そのため区分は TOPIX の構成銘柄ファイルから取る（下の TOPIX_WEIGHT_URL）。
分からない銘柄は丸めずに返す（誤った丸めより、丸めないほうが害が小さい）。
"""
from __future__ import annotations

import io

# 区分
KIND_TOPIX500 = "topix500"
KIND_ETF1 = "etf1"          # 売買単位が1口のETF等
KIND_OTHER = "other"
KINDS = (KIND_TOPIX500, KIND_ETF1, KIND_OTHER)
KIND_JP = {
    KIND_TOPIX500: "TOPIX500構成銘柄",
    KIND_ETF1: "売買単位1口のETF等",
    KIND_OTHER: "その他の銘柄",
}

# (この値段以下, TOPIX500, 1口ETF等, その他)。公式表のとおり。
# 上限を超える値段は最後の行を使う。
TABLE = (
    (1_000, 0.1, 1, 1),
    (3_000, 0.5, 1, 1),
    (5_000, 1, 1, 5),
    (10_000, 1, 1, 10),
    (30_000, 5, 5, 10),
    (50_000, 10, 10, 50),
    (100_000, 10, 10, 100),
    (300_000, 50, 50, 100),
    (500_000, 50, 50, 500),
    (1_000_000, 100, 100, 1_000),
    (3_000_000, 500, 500, 1_000),
    (5_000_000, 1_000, 1_000, 5_000),
    (10_000_000, 1_000, 1_000, 10_000),
    (30_000_000, 5_000, 5_000, 10_000),
    (50_000_000, 10_000, 10_000, 50_000),
    (float("inf"), 10_000, 10_000, 100_000),
)
_COL = {KIND_TOPIX500: 1, KIND_ETF1: 2, KIND_OTHER: 3}

# TOPIX の構成銘柄とニューインデックス区分（Core30 / Large70 / Mid400 / Small 1 / Small 2）。
# 1ファイル・約100KB。TOPIX500 = Core30 ＋ Large70 ＋ Mid400。
TOPIX_WEIGHT_URL = ("https://www.jpx.co.jp/automation/markets/indices/topix/files/"
                    "topixweight_j.csv")
TOPIX500_SEGMENTS = ("TOPIX Core30", "TOPIX Large70", "TOPIX Mid400")


def tick(price, kind=KIND_OTHER):
    """その値段の呼値の単位。読めない値段は None。"""
    try:
        p = float(price)
    except (TypeError, ValueError):
        return None
    if p <= 0:
        return None
    col = _COL.get(kind, _COL[KIND_OTHER])
    for upper, *cols in TABLE:
        if p <= upper:
            return float(cols[col - 1])
    return float(TABLE[-1][col])


def _snap(price, kind, up):
    t = tick(price, kind)
    if t is None:
        return None
    p = float(price)
    n = p / t
    # 浮動小数の端数で1つずれないように、ごく小さい誤差は同じ値とみなす
    k = round(n)
    if abs(n - k) < 1e-9:
        return round(k * t, 4)
    import math
    k = math.ceil(n) if up else math.floor(n)
    return round(k * t, 4)


def round_up(price, kind=KIND_OTHER):
    """呼値の単位に切り上げる。ストップ高に使う。"""
    return _snap(price, kind, up=True)


def round_down(price, kind=KIND_OTHER):
    """呼値の単位に切り下げる。ストップ安に使う。"""
    return _snap(price, kind, up=False)


def is_on_tick(price, kind=KIND_OTHER):
    """すでに呼値の単位に乗っているか。"""
    got = round_up(price, kind)
    return got is not None and abs(got - float(price)) < 1e-9


def parse_topix_weight(raw):
    """TOPIX構成銘柄ファイルから {コード: ニューインデックス区分} を作る。"""
    import pandas as pd
    if not raw:
        return {}
    txt = None
    for enc in ("cp932", "utf-8-sig", "utf-8"):
        try:
            txt = raw.decode(enc) if isinstance(raw, (bytes, bytearray)) else str(raw)
            break
        except Exception:
            continue
    if txt is None:
        return {}
    try:
        df = pd.read_csv(io.StringIO(txt), dtype=str)
    except Exception:
        return {}
    cols = {c.strip(): c for c in df.columns}
    code_col = cols.get("コード")
    seg_col = cols.get("ニューインデックス区分")
    if not code_col or not seg_col:
        return {}
    out = {}
    for code, seg in zip(df[code_col], df[seg_col]):
        c = str(code).strip()
        if c and c.lower() != "nan":
            out[c] = str(seg).strip()
    return out


def kind_of(code, segments=None, lot_size=None, is_etf=None):
    """銘柄の区分。分からなければ None（丸めない）。

    segments は parse_topix_weight() の結果。渡されなければ TOPIX の判定が
    できないので、ETFと分かっている場合を除いて None を返す。
    """
    if is_etf and _one_lot(lot_size):
        return KIND_ETF1
    if not segments:
        return None
    seg = segments.get(str(code).strip())
    if seg is None:
        # ファイルがあって、そこに無い＝TOPIXの構成銘柄ではない＝その他の銘柄
        return KIND_OTHER
    return KIND_TOPIX500 if seg in TOPIX500_SEGMENTS else KIND_OTHER


def _one_lot(lot_size):
    try:
        return int(float(lot_size)) == 1
    except (TypeError, ValueError):
        return False


def fetch_segments(fetch=None, timeout=60):
    """TOPIXの区分表を取る。取れなければ空（丸めない方に倒れる）。"""
    if fetch is None:
        from .bulk import fetch_public_url as fetch
    try:
        return parse_topix_weight(fetch(TOPIX_WEIGHT_URL, timeout=timeout))
    except Exception:
        return {}
