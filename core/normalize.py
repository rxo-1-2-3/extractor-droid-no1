# -*- coding: utf-8 -*-
"""表記ゆれを1か所で吸収する。

取得元が多いほど、同じものが違う綴りで来る。放っておくと
「JOINが静かに0件になる」「和名の列を掴んだら98%欠損」といった、
エラーも出ないのに結果だけ間違う事故になる。ここはその吸収層。

扱うもの
  ・セッション名（DAY / 'DAY ' / DAYU / NGHT）
  ・33業種・17業種の名前（中黒や末尾「業」の有無）
  ・四本値の列名（始値/高値/安値/終値 と open/high/low/close）
  ・証券コード（4桁数字・4桁英数・5桁・.T付き。必ず文字列で扱う）
  ・制限値幅がどの市場のものか（東証どおりか、Uマーケットの約2倍か）

ここでは判定と変換だけを行う。取得や保存はしない。
"""

from __future__ import annotations

import re
import unicodedata

# ── セッション ───────────────────────────────────────────────────────────
# Japannext は CSV の Market 列が 'DAY'、JSON の Group キーが 'DAY '（末尾に空白）。
# == 'DAY' で比べると JSON 側が 0 件になって気づけないので、必ずここを通す。
SESSION_LABELS = {
    "DAY": "J-Market 昼",
    "DAYX": "X-Market 昼",
    "DAYU": "U-Market 昼（制限値幅は東証の約2倍）",
    "NGHT": "夜間（ナイト）",
    "JGB": "国債",
}


def canon_session(v) -> str:
    """'DAY ' / ' dayu' / 'NGHT' → 'DAY' / 'DAYU' / 'NGHT'。不明ならそのまま大文字化。"""
    s = unicodedata.normalize("NFKC", str(v or "")).strip().upper()
    s = re.sub(r"\s+", "", s)
    return s


def session_label(v) -> str:
    """セッションの説明。Uマーケットは値幅が違うことを名前に入れる。"""
    key = canon_session(v)
    return SESSION_LABELS.get(key, key)


def same_session(a, b) -> bool:
    return canon_session(a) == canon_session(b) and canon_session(a) != ""


# ── 業種名 ──────────────────────────────────────────────────────────────
# 指数側（正本）は「ガラス・土石製品」「倉庫・運輸関連業」、銘柄側は中黒と
# 末尾「業」が落ちた「ガラス土石製品」「倉庫運輸関連」。
# 正しい一覧を抱え込むと取引所の変更で古くなるので、
# 「比較用のキー」を作って突き合わせる方式にする。
_SECTOR_DROP = re.compile(r"[・、，,\s　・]")


def sector_key(name) -> str:
    """業種名の比較用キー。中黒・読点・空白を除き、末尾の「業」を落とす。

    「ガラス・土石製品」「ガラス土石製品」→ どちらも ガラス土石製品
    「倉庫・運輸関連業」「倉庫運輸関連」  → どちらも 倉庫運輸関連
    「不動産業」「不動産」                → どちらも 不動産
    """
    s = unicodedata.normalize("NFKC", str(name or "")).strip()
    s = _SECTOR_DROP.sub("", s)
    while s.endswith("業") and len(s) > 1:
        s = s[:-1]
    return s


def unify_sectors(values):
    """同じ業種を指す表記を1つに揃える。

    同じキーに複数の綴りが来たら、中黒を含む方（＝指数側の正本の形）を採る。
    どれも中黒が無ければ、いちばん長い綴りを採る（「倉庫運輸関連業」>「倉庫運輸関連」）。
    戻り値は {元の綴り: 揃えたあとの綴り}。
    """
    best: dict[str, str] = {}
    for raw in values:
        name = str(raw or "").strip()
        if not name:
            continue
        key = sector_key(name)
        if not key:
            continue
        cur = best.get(key)
        if cur is None:
            best[key] = name
            continue
        if ("・" in name) and ("・" not in cur):
            best[key] = name
        elif ("・" in name) == ("・" in cur) and len(name) > len(cur):
            best[key] = name
    return {str(v).strip(): best[sector_key(v)]
            for v in values if str(v or "").strip() and sector_key(v) in best}


def unify_sector_column(series):
    """業種列の表記を揃えた列を返す（pandas の Series）。"""
    table = unify_sectors(series.dropna().unique().tolist())
    return series.map(lambda v: table.get(str(v).strip(), v))


# ── 四本値の列名 ─────────────────────────────────────────────────────────
# 同じ株価データなのに和名と英名の2流派がある。横結合すると両方が並び、
# 片方（和名側）がほぼ空のまま残って「掴んだら98%欠損」になる。
OHLC_ALIASES = {
    "open": "始値", "high": "高値", "low": "安値", "close": "終値",
    "volume": "出来高", "adj_close": "調整後終値", "adjclose": "調整後終値",
    "turnover": "売買代金", "vwap": "VWAP",
    "始値": "始値", "高値": "高値", "安値": "安値", "終値": "終値",
    "出来高": "出来高", "調整後終値": "調整後終値",
}
# 「終値」に相当する綴り。現在値・後場終値も同じ場所を指す。
CLOSE_ALIASES = ("終値", "close", "現在値", "後場終値", "Close")


def split_prefix(column):
    """'Y_open' → ('Y_', 'open')。接頭辞が無ければ ('', 列名)。"""
    name = str(column or "").strip()
    m = re.match(r"^([A-Za-z]_)(.+)$", name)
    return (m.group(1), m.group(2)) if m else ("", name)


def ohlc_target(column):
    """列名が四本値のどれに当たるか（和名で返す）。該当しなければ None。

    接頭辞（J_ / Y_ / P_ など）は付いたままでも見分ける。
    """
    _, body = split_prefix(column)
    body = unicodedata.normalize("NFKC", body).strip().lower().replace(" ", "")
    return OHLC_ALIASES.get(body)


def unify_ohlc(df):
    """和名と英名の四本値が並んでいる表を、和名1系統に寄せる。

    ・英名列だけなら和名に改名する（Y_open → Y_始値）
    ・両方あるなら和名側に寄せ、空欄を英名側の値で埋めてから英名列を落とす
    ・値が両方ある行は和名側を残す（これまでの値を書き換えない）
    ・接頭辞（J_ / Y_ / P_）ごとに別の系統として扱う。J_open を Y_始値 に混ぜない
    戻り値は (新しい表, 直した内容のメモ)。
    """
    notes: list[str] = []
    groups: dict[tuple[str, str], list[str]] = {}
    for col in list(df.columns):
        target = ohlc_target(col)
        if target:
            pre, _ = split_prefix(col)
            groups.setdefault((pre, target), []).append(col)

    out = df
    for (pre, target), cols in groups.items():
        want = f"{pre}{target}"
        jp = [c for c in cols if str(c) == want]
        en = [c for c in cols if c not in jp]
        if not en:
            continue
        if out is df:
            out = df.copy()
        if not jp:
            out = out.rename(columns={en[0]: want})
            notes.append(f"{en[0]} → {want}")
            en = en[1:]
        for c in en:
            before = int(out[want].notna().sum())
            filled = out[want]
            blank = filled.isna() | (filled.astype(str).str.strip() == "")
            out[want] = filled.where(~blank, out[c])
            after = int(out[want].notna().sum())
            if after > before:
                notes.append(f"{c} で {want} の空欄 {after - before:,}件を埋めた")
            out = out.drop(columns=[c])
            notes.append(f"{c} を {want} に統合")
    return out, notes


# ── 証券コード ───────────────────────────────────────────────────────────
# 634A / 135A 型があるので、コードは必ず文字列。int で読むと JOIN が 0 件になる。
_CODE_OK = re.compile(r"^(?:\d{3}[0-9A-Za-z]|\d{4}[0-9A-Za-z]?)$")


def canon_code(v) -> str:
    """'1301' / 1301 / '13010' / '7203.T' / ' 634a ' → '1301' / '634A'。

    5桁数字は末尾のチェック桁を落として4桁にする。英字は大文字へ。
    読めないものは空文字（捨てずに呼び出し側で記録できるように）。
    """
    s = unicodedata.normalize("NFKC", str(v if v is not None else "")).strip().upper()
    s = s.split(".")[0].strip()
    s = re.sub(r"[^0-9A-Z]", "", s)
    if not s:
        return ""
    if re.fullmatch(r"\d{5}", s):
        return s[:4]
    if _CODE_OK.fullmatch(s):
        return s[:4] if len(s) > 4 else s
    return ""


def read_codes(series):
    """コード列を必ず文字列の正規化済みコードにする（pandas の Series）。"""
    return series.map(canon_code)


# ── 制限値幅がどの市場のものか ────────────────────────────────────────────
#  Japannext の U-Market は、同社の公表資料で制限値幅が東証の約2倍と定められている。
#  つまり「2倍だからデータが壊れている」のではなく「東証の値ではない」。
#  ストップ高・ストップ安の判定に使うと必ず外れるので、どちらの値かを見分ける。
def classify_limit(base_price, upper=None, lower=None, tol=0.02):
    """基準値段と上下限から、その値幅がどの市場のものかを言う。

    戻り値は "東証どおり" / "東証の約2倍（Uマーケット等）" / "不明" / "判定不能"。
    """
    from . import pricerange

    def num(x):
        try:
            if x is None or str(x).strip() == "":
                return None
            return float(str(x).replace(",", ""))
        except (TypeError, ValueError):
            return None

    b, up, lo = num(base_price), num(upper), num(lower)
    if b is None or b <= 0:
        return "判定不能"
    tse = pricerange.limit_width(b)
    if not tse:
        return "判定不能"
    widths = [w for w in ((up - b) if up is not None else None,
                          (b - lo) if lo is not None else None) if w is not None and w > 0]
    if not widths:
        return "判定不能"
    ratios = [w / tse for w in widths]
    if all(abs(r - 1.0) <= tol for r in ratios):
        return "東証どおり"
    if all(abs(r - 2.0) <= tol * 2 for r in ratios):
        return "東証の約2倍（Uマーケット等）"
    return "不明"


def tse_limit_columns(base_price):
    """基準値段から、東証ルールのストップ高・ストップ安を出す。

    PTSのファイルに入っている値幅をそのまま使わせないための、こちら側の正解列。
    """
    from . import pricerange

    try:
        b = float(str(base_price).replace(",", ""))
    except (TypeError, ValueError):
        return None
    if b <= 0:
        return None
    r = pricerange.price_range(b)       # {"基準値段","制限値幅","ストップ高","ストップ安"}
    return {"東証値幅": r["制限値幅"], "東証ストップ高": r["ストップ高"],
            "東証ストップ安": r["ストップ安"]}


# ── コード列の列名ゆれ（B-7）とdtype（B-6）────────────────────────────────
# 同じ「証券コード」が6通りの名前で来る。さらに 4桁数字だけの列は int で読まれ、
# 634A 型が混ざる列は object で読まれるので、同じコードが別物になって JOIN が0件になる。
CODE_COL_NAMES = ("証券コード", "コード", "銘柄コード", "銘柄コード(code)", "seccode",
                  "TTCODE", "TTCODE2", "Local Code", "LocalCode", "code", "Code",
                  "銘柄コード（4桁）", "証券コード(4桁)")


def code_columns(df):
    """表の中のコード列を、上の名前の並び順で探す。"""
    have = {str(c).strip(): c for c in df.columns}
    return [have[n] for n in CODE_COL_NAMES if n in have]


def fix_code_columns(df, add_canonical=True):
    """コード列を必ず正規化済みの文字列にし、無ければ『証券コード』列を足す。

    ・1301 / '13010' / ' 634a ' → '1301' / '1301' / '634A'
    ・読めない値は空文字（行は消さない。理念3）
    ・add_canonical が真なら、別名の列しか無いときに『証券コード』を先頭に足す
    戻り値は (新しい表, 直した列名の一覧)。
    """
    cols = code_columns(df)
    if not cols:
        return df, []
    out = df.copy()
    for col in cols:
        out[col] = read_codes(out[col].astype(object))
    if add_canonical and "証券コード" not in [str(c).strip() for c in out.columns]:
        out.insert(0, "証券コード", out[cols[0]])
    return out, [str(c) for c in cols]
