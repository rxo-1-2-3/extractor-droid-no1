# -*- coding: utf-8 -*-
"""制限値幅の拡大（2営業日連続で該当した銘柄の、翌営業日の値幅）。

これまで「制限値幅_該当銘柄」CSVは取って保存するだけで、
**2営業日連続したかどうかの判定はしていなかった**（core/jpxsources.py に
「【未実装】」と書いてあったもの）。ストップ高・安の予想では、値幅が拡大すると
ストップ値段そのものが変わるので、ここが抜けていると予想値がずれる。

東証の公式ルール（https://www.jpx.co.jp/equities/trading/domestic/06.html）:

  内国株  2営業日連続で次のどちらかに該当すると、翌営業日から制限値幅を拡大する。
            (1) ストップ高(安)となり、かつストップ配分も行われず売買高が0株
            (2) 売買高が0株のまま午後立会終了を迎え、午後立会終了時に限り
                ストップ高(安)で売買が成立し、かつストップ高(安)に買(売)呼値の残数あり
  ETF等   ETF・ETN・レバレッジ商品は、ストップ高(安)の値段で立会を終了した場合、
          **1営業日で**翌営業日から拡大する（内国株より条件がゆるい）。
  対象外  重複上場外国銘柄はファイルに載るが、原則として拡大しない。

拡大の中身（マーケットニュースの実例で確かめた値）:

  ・拡大するのは**該当した側だけ**。反対側は通常のまま。
      例 2026/03/17 (株)山王 3441
         基準値段 2,027円／制限値幅(上限) 2,000円（下限は通常どおり 500円）
  ・幅は**通常の4倍**。上の例は 500円 → 2,000円。
    2026/09/29 4178（150→600）、2025/12/05 4516（1,000→4,000）、
    2026/11/09 2914（下限 1,000→4,000）でも 4倍で一致した。
  ・拡大後、ストップ高(安)以外の値段で売買が成立すると、その翌営業日から通常に戻る。
    ストップ値段でのみ成立した場合や、売買がないままストップ気配で引けた場合は継続する。
    （この「いつ戻るか」は該当CSVだけでは分からないので、ここでは判定しない）

【分かっていない点】ストップ値段そのものは呼値の単位に丸められることがある。
マーケットニュース13件で検算したところ、制限値幅（幅そのもの）は13件すべて4倍で
一致したが、ストップ高の値段は2件だけ計算値と数円ずれた
（3441 計算4,027→告示4,030／7133 計算4,041→告示4,045。どちらも5円単位への切り上げ）。
一方 4516（計算9,023＝告示9,023）のように丸めない例もあり、呼値の単位は銘柄によって
違う（TOPIX100構成銘柄は刻みが細かい）。どの銘柄がどの刻みかをこのモジュールは
持っていないので、**値段は計算値として出し、公式告示があればそちらを優先する**。
食い違いは「告示と計算の差」シートに出る（_pricerange_official）。

このモジュールは保存済みの原本を読むだけで、通信はしない。
"""

from __future__ import annotations

import os
import re
from datetime import date, datetime

from .settings import RAW_DIR

EXPAND_FACTOR = 4          # 通常の制限値幅の何倍に広がるか（実例で確認）
CONSECUTIVE_STOCK = 2      # 内国株：何営業日連続で該当したら拡大するか
CONSECUTIVE_ETF = 1        # ETF・ETN・レバレッジ商品：1営業日で拡大

# ストップ情報の種別（JPXのページに明記されている）
KIND_UP = {"1", "3"}       # 1:ストップ高 2:ストップ安 3:ストップ高気配 4:ストップ安気配
KIND_DOWN = {"2", "4"}
SIDE_JP = {"up": "上限（ストップ高側）", "down": "下限（ストップ安側）"}

# 原本の名前。_save_raw は "<取得元>_<シート名>" で保存する。
STOCK_STEM = "jpx_制限値幅_該当銘柄"
ETF_STEM = "jpx_制限値幅_該当ETF"

_CODE_COLS = ("コード", "銘柄コード", "証券コード", "code")
_KIND_COLS = ("種別", "ストップ情報の種別", "区分", "kind")


def side_of(kind):
    """種別（1〜4）から、どちら側に張り付いたかを返す。読めなければ None。"""
    s = str(kind or "").strip()
    s = re.sub(r"[^0-9]", "", s)[:1]
    if s in KIND_UP:
        return "up"
    if s in KIND_DOWN:
        return "down"
    return None


def _pick_col(df, names):
    for c in df.columns:
        label = str(c).strip()
        for n in names:
            if label == n or n in label:
                return c
    return None


def read_day(df):
    """1日分の該当銘柄表を {証券コード: {"up"/"down"}} にする。

    種別の列が無い表（古い形）では、どちら側か分からないので両側扱いにはせず、
    "?" を入れて判定から外す。黙って上側と決めつけると予想値がずれる。
    """
    from .normalize import canon_code
    out = {}
    if df is None or getattr(df, "empty", True):
        return out
    ccol = _pick_col(df, _CODE_COLS)
    kcol = _pick_col(df, _KIND_COLS)
    if ccol is None:
        return out
    for _, row in df.iterrows():
        code = canon_code(row[ccol])
        if not code:
            continue
        side = side_of(row[kcol]) if kcol is not None else None
        out.setdefault(code, set()).add(side or "?")
    return out


def _raw_files(stem):
    """保存済みの原本を {日付: パス} で返す。フォルダ名が取得日。"""
    found = {}
    if not os.path.isdir(RAW_DIR):
        return found
    for day in sorted(os.listdir(RAW_DIR)):
        try:
            d = date.fromisoformat(day)
        except ValueError:
            continue
        folder = os.path.join(RAW_DIR, day)
        if not os.path.isdir(folder):
            continue
        for name in sorted(os.listdir(folder)):
            if name.startswith(stem) and name.lower().endswith((".csv", ".xls", ".xlsx")):
                found[d] = os.path.join(folder, name)
                break
    return found


def _read_table(path):
    """CSVでもExcelでも読む。文字コードは Shift_JIS → UTF-8 の順に試す。"""
    import pandas as pd
    if path.lower().endswith((".xls", ".xlsx")):
        from .utils import read_excel_bytes
        with open(path, "rb") as fh:
            return read_excel_bytes(fh.read(), os.path.basename(path))
    for enc in ("cp932", "utf-8-sig", "utf-8"):
        try:
            return pd.read_csv(path, encoding=enc, dtype=str)
        except (UnicodeDecodeError, ValueError):
            continue
    return None


def history(stem=STOCK_STEM, days=30):
    """保存済みの原本を読んで {日付: {コード: 側の集合}} を作る。"""
    out = {}
    files = _raw_files(stem)
    for d in sorted(files)[-days:]:
        try:
            df = _read_table(files[d])
        except Exception:
            continue
        got = read_day(df)
        if got:
            out[d] = got
    return out


def _prev_business(d, is_business):
    """d の前の営業日。見つからなければ None（10日まで遡る）。"""
    from datetime import timedelta
    for back in range(1, 11):
        cand = d - timedelta(days=back)
        if is_business is None or is_business(cand):
            return cand
    return None


def streaks(hist, is_business=None):
    """各日について、コードごとの「連続して該当している日数」を数える。

    戻り値: {日付: {(コード, 側): 連続日数}}
    前の営業日にも同じ側で載っていれば連ばす。側が分からない行（"?"）は数えない。
    """
    out = {}
    for d in sorted(hist):
        prev_day = _prev_business(d, is_business)
        prev = out.get(prev_day, {}) if prev_day else {}
        today = {}
        for code, sides in hist[d].items():
            for side in sides:
                if side == "?":
                    continue
                today[(code, side)] = prev.get((code, side), 0) + 1
        out[d] = today
    return out


def expanded(base_price, side, tick_kind=None):
    """拡大後の値幅とストップ値段。該当した側だけ広げ、反対側は通常のまま。

    tick_kind を渡すと、ストップ値段を呼値の単位に合わせる
    （ストップ高は切り上げ、ストップ安は切り下げ）。
    東証の告示で実際にそうなっている。
      3441  2,027＋2,000 = 4,027 → 告示 4,030（その他の銘柄・5円刻み）
      4516  5,023＋4,000 = 9,023 → 告示 9,023（TOPIX500・1円刻み＝丸め不要）
    区分が分からないときは渡さない。一律に丸めると 4516 を 9,030 にして
    しまい、かえって告示から離れる。
    """
    from . import ticksize
    from .pricerange import STOP_LOW_FLOOR, limit_width
    try:
        base = float(base_price)
    except (TypeError, ValueError):
        return None
    normal = limit_width(base)
    if normal is None:
        return None
    wide = normal * EXPAND_FACTOR
    up = wide if side == "up" else normal
    down = wide if side == "down" else normal
    high, low = base + up, base - down
    if tick_kind:
        snapped_high = ticksize.round_up(high, tick_kind)
        snapped_low = ticksize.round_down(low, tick_kind) if low > 0 else low
        if snapped_high is not None:
            high = snapped_high
        if snapped_low is not None:
            low = snapped_low
    return {
        "基準値段": base,
        "通常の制限値幅": normal,
        "拡大する側": SIDE_JP.get(side, side),
        "拡大後の制限値幅": wide,
        "ストップ高": high,
        # 0円以下にはしない。既存の price_range と同じ最小呼値で止める
        # （4倍に広げると、値がさ株では下限が0を割ることがある）
        "ストップ安": max(STOP_LOW_FLOOR, low),
        "呼値の区分": ticksize.KIND_JP.get(tick_kind, "不明（丸めなし）"),
    }


# ── 拡大が通常に戻る日 ────────────────────────────────────────────────
# 公式告示の注記（2026-10-15 ほか、確認した10本すべて同じ文言）:
#   「ストップ高（安）以外の値段で売買が成立した場合には、その翌営業日から
#     通常の制限値幅に戻ります（ストップ高（安）値段でのみ売買が成立した
#     場合や、売買がないままストップ高（安）気配で立会終了となった場合に
#     おいては、制限値幅の拡大を継続します）」
#
# **解除の告示は出ない。** JPXが出すのは拡大の告示だけなので、四本値と
# 出来高から判定するしかない。必要な材料は prices 表にある。
#
# 実データで検算した例（3297 東武住販。2026-10-15 の告示で 10-16 から
# 上限1,600円に拡大。基準値段1,760円・ストップ高3,360円）:
#   10-16  1994/1995/1993/1994  出来高285,000
#          → ストップ高3,360以外の値段で成立 → 10-19 から通常に戻る
#   拡大は 10-16 の1日だけだった。
def _next_business(day, is_business=None):
    """その日の翌営業日。"""
    from datetime import timedelta
    d = day + timedelta(days=1)
    while is_business and not is_business(d):
        d += timedelta(days=1)
    return d


CONTINUE_NO_TRADE = "売買高が0（ストップ気配のまま終了）"
CONTINUE_STOP_ONLY = "ストップ値段でのみ約定"
RELEASED = "ストップ値段以外で約定"


def _num(v):
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return None if f != f else f          # NaN を弾く


def traded_off_stop(bar, stop_high=None, stop_low=None):
    """その日がストップ値段以外で成立したか。(判定, 理由) を返す。

    判定は True（解除＝翌営業日から通常）/ False（継続）/ None（分からない）。
    """
    if not bar:
        return None, "四本値が無い"
    vol = _num(bar.get("volume"))
    o, h, l, c = (_num(bar.get(k)) for k in ("open", "high", "low", "close"))
    if vol is not None and vol <= 0:
        return False, CONTINUE_NO_TRADE
    vals = [x for x in (o, h, l, c) if x is not None]
    if not vals:
        return None, "四本値が無い"
    stops = [x for x in (_num(stop_high), _num(stop_low)) if x is not None]
    if not stops:
        return None, "ストップ値段が分からない"
    # 全部の値段がストップのどれかに一致＝ストップでのみ成立
    if all(any(abs(v - st) < 1e-6 for st in stops) for v in vals):
        return False, CONTINUE_STOP_ONLY
    return True, RELEASED


def release_date(bars, start, stop_high=None, stop_low=None, is_business=None):
    """拡大の効力発生日 `start` から順に見て、通常に戻る日を返す。

    戻り値は (戻る日 or None, 理由, 根拠にした日)。
    None は「まだ拡大が続いている（または判定できない）」。
    """
    from datetime import date, timedelta
    rows = sorted((b for b in (bars or []) if str(b.get("date") or "") >= str(start)),
                  key=lambda b: str(b.get("date")))
    for bar in rows:
        off, why = traded_off_stop(bar, stop_high, stop_low)
        if off is None:
            return None, why, str(bar.get("date"))
        if off:
            d = str(bar.get("date"))
            try:
                nxt = date.fromisoformat(d) + timedelta(days=1)
            except ValueError:
                return None, why, d
            while is_business and not is_business(nxt):
                nxt += timedelta(days=1)
            return nxt.isoformat(), why, d
        # 継続。次の営業日を見る
    last = str(rows[-1].get("date")) if rows else ""
    return None, (CONTINUE_STOP_ONLY if rows else "効力発生日以降の四本値が無い"), last


def judge(as_of=None, is_business=None, days=30, closes=None, segments=None,
          bars=None):
    """翌営業日に値幅が拡大する銘柄を出す。

    as_of    … 判定する日（既定は原本のいちばん新しい日）
    closes   … {証券コード: 基準値段}。あればストップ値段まで出す
    戻り値    … (内国株の行, ETF等の行, 覚書)
    """
    from . import ticksize
    notes = []
    rows_stock, rows_etf = [], []
    for stem, need, kind_label, bucket in (
            (STOCK_STEM, CONSECUTIVE_STOCK, "内国株", rows_stock),
            (ETF_STEM, CONSECUTIVE_ETF, "ETF・ETN等", rows_etf)):
        hist = history(stem, days=days)
        if not hist:
            notes.append(f"{kind_label}：保存済みの「{stem}」が見つかりません")
            continue
        day = as_of or max(hist)
        if day not in hist:
            notes.append(f"{kind_label}：{day} の原本がありません"
                         f"（いちばん新しいのは {max(hist)}）")
            continue
        st = streaks(hist, is_business).get(day, {})
        unknown = sum(1 for sides in hist[day].values() if sides == {"?"})
        if unknown:
            notes.append(f"{kind_label}：種別の列が読めない行が {unknown} 件あり、"
                         "どちら側か分からないので判定から外しました")
        for (code, side), n in sorted(st.items()):
            if n < need:
                continue
            row = {"証券コード": code, "該当した側": SIDE_JP.get(side, side),
                   "連続した営業日数": n, "判定日": day.isoformat(),
                   "区分": kind_label, "拡大の条件": f"{need}営業日連続"}
            base = (closes or {}).get(code)
            # 呼値の単位は銘柄の区分で変わる。区分表が無ければ丸めない
            tk = ticksize.kind_of(code, segments,
                                  is_etf=(kind_label != "内国株")) if segments else None
            calc = expanded(base, side, tk) if base is not None else None
            if calc:
                row.update(calc)
                # 拡大の効力発生日は判定日の翌営業日
                eff = _next_business(day, is_business)
                row["拡大の開始日"] = eff.isoformat()
                rel, why, on = release_date((bars or {}).get(code), eff.isoformat(),
                                            calc.get("ストップ高"), calc.get("ストップ安"),
                                            is_business)
                row["通常に戻る日"] = rel or "（継続中）"
                row["戻る判定の理由"] = why
                row["戻る判定に見た日"] = on or ""
            else:
                row["基準値段"] = "（終値が無いため未計算）"
            bucket.append(row)
        notes.append(f"{kind_label}：{day} 時点で該当 {len(hist[day])} 銘柄、"
                     f"うち拡大は {len(bucket)} 件")
    notes.append("重複上場外国銘柄はファイルに載りますが、原則として拡大しません"
                 "（ここでは区別していないので、外国銘柄が混じることがあります）")
    if bars:
        notes.append("通常に戻る日は、効力発生日以降の四本値と売買高から判定しています"
                     "（ストップ値段以外で成立した日の翌営業日。売買高0や"
                     "ストップ値段のみの成立は継続）。解除の告示は出ないため推定です")
    else:
        notes.append("四本値が無いため、通常に戻る日を判定していません"
                     "（拡大したままの前提で出しています）")
    if segments:
        notes.append(f"ストップ値段は呼値の単位に合わせています"
                     f"（TOPIXの区分表 {len(segments)}銘柄を使用。"
                     "ストップ高は切り上げ、ストップ安は切り下げ）")
    else:
        notes.append("TOPIXの区分表が無いため、ストップ値段を呼値の単位に"
                     "丸めていません（告示と数円ずれることがあります）")
    return rows_stock, rows_etf, notes
