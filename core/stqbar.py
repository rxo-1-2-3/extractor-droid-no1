# -*- coding: utf-8 -*-
"""JPX日報「株式相場表」(stq_YYYYMMDD.pdf) を判定機能(C)の公式株価元にする。

なぜ必要か（理念2：公式の配布物を先に使う）
  判定機能はこれまでローカルDBの4本値（Yahoo由来）を使っていた。
  stq は東京証券取引所が大引け後に出す公式の相場表で、
    ・1銘柄ごとに **前場と後場の四本値が別々に** 載っている
    ・その日の確定値（速報ではない）
  ため、Yahooの取得が不要になり、「一時ストップ高」「一時ストップ安」が
  どちらの立会で起きたかまで公式値で言える。

日足への畳み方
  始値 = 前場始値（無ければ後場始値。前場が売買不成立の銘柄）
  高値 = max(前場高値, 後場高値)
  安値 = min(前場安値, 後場安値)
  終値 = 後場終値（無ければ前場終値。後場が売買不成立の銘柄）
  前場・後場の高安はそのまま別キーで持たせ、judge_one が立会の判定に使う。

updated_at は「<日付>T15:45:00」を入れる。stq は大引け後に出る公式資料で
常に確定値なので、ledger._is_final が確定と判断できる最小の時刻を渡している
（ここを空にすると当日分が pending になってしまう）。
"""

import re
from datetime import date as _date

from .pdfparse import parse_quotes

SOURCE = "JPX日報stq"
# ledger.FINAL_CUTOFF（15:45）以上であれば確定扱いになる。stqは大引け後の公式資料。
FINAL_TIME = "15:45:00"

_D_JP = re.compile(r"(20\d{2})\s*年\s*(\d{1,2})\s*月\s*(\d{1,2})\s*日")
_D_NAME = re.compile(r"(20\d{2})(\d{2})(\d{2})")
_AM = ("前場始値", "前場高値", "前場安値", "前場終値")
_PM = ("後場始値", "後場高値", "後場安値", "後場終値")


def _f(v):
    try:
        if v is None or str(v).strip() in ("", "-", "－", "nan", "None"):
            return None
        return float(str(v).replace(",", ""))
    except Exception:
        return None


def trade_date(raw=None, filename=None, text=None):
    """相場表の日付を YYYY-MM-DD で返す。見出し→ファイル名の順に見る。無ければ None。"""
    if text is None and raw is not None:
        from .pdfparse import extract_text_lines
        try:
            text = "\n".join(extract_text_lines(raw)[:40])
        except Exception:
            text = ""
    m = _D_JP.search(text or "")
    if m:
        return f"{m.group(1)}-{int(m.group(2)):02d}-{int(m.group(3)):02d}"
    m = _D_NAME.search(str(filename or ""))
    if m:
        return f"{m.group(1)}-{m.group(2)}-{m.group(3)}"
    return None


def bars_from_frame(df, date):
    """parse_quotes の結果（QUOTE_COLS）を {証券コード: 日足} にする。
    前場・後場どちらも売買不成立の銘柄は入れない（値が無いものを0にはしない＝理念3）。"""
    out = {}
    if df is None or df.empty or "証券コード" not in df.columns:
        return out
    cols = set(df.columns)
    for rec in df.to_dict("records"):
        code = str(rec.get("証券コード") or "").strip()
        if not code:
            continue
        am = [_f(rec.get(c)) if c in cols else None for c in _AM]
        pm = [_f(rec.get(c)) if c in cols else None for c in _PM]
        o = am[0] if am[0] is not None else pm[0]
        c_ = pm[3] if pm[3] is not None else am[3]
        his = [x for x in (am[1], pm[1]) if x is not None]
        los = [x for x in (am[2], pm[2]) if x is not None]
        if o is None and c_ is None and not his and not los:
            continue                                   # 終日売買不成立
        out[code] = {
            "open": o, "high": max(his) if his else None,
            "low": min(los) if los else None, "close": c_,
            "updated_at": f"{date}T{FINAL_TIME}" if date else None,
            "source": SOURCE, "date": date,
            "前場始値": am[0], "前場高値": am[1], "前場安値": am[2], "前場終値": am[3],
            "後場始値": pm[0], "後場高値": pm[1], "後場安値": pm[2], "後場終値": pm[3],
            "名称": rec.get("銘柄名"),
        }
    return out


def load(raw, filename=None):
    """stqのPDFを読んで (日付, {コード: 日足}) を返す。日付が読めなければ (None, {})。"""
    df = parse_quotes(raw)
    d = trade_date(raw=raw, filename=filename)
    if not d:
        return None, {}
    return d, bars_from_frame(df, d)


def make_get_bar(packs, fallback=None):
    """判定用の get_bar(code, date) を作る。
    packs は [(日付, {コード: 日足}), …]。複数日のstqを渡せる（日付ごとに引く）。
    その日のstqに銘柄が無ければ fallback(code, date) に回す（DBの4本値など）。
    stqの日付と台帳の日付が合わない行は、黙って別の日の値を使わず fallback に回す。"""
    byday = {}
    for d, bars in packs:
        if d:
            byday.setdefault(d, {}).update(bars)

    def get_bar(code, date):
        b = byday.get(date, {}).get(str(code))
        if b is not None:
            return b
        return fallback(code, date) if fallback else None

    return get_bar


def coverage(packs, recs):
    """台帳の行のうち、何件がstqで埋まるかを数える。画面に出す用。"""
    byday = {}
    for d, bars in packs:
        if d:
            byday.setdefault(d, set()).update(bars)
    need = {(r.get("date"), str(r.get("code") or "")) for r in recs if r.get("code")}
    hit = sum(1 for d, c in need if c in byday.get(d, ()))
    return {"rows": len(need), "stq": hit, "dates": sorted(byday),
            "codes": sum(len(v) for v in byday.values())}


def today_iso():
    return _date.today().isoformat()
