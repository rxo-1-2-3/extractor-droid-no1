# -*- coding: utf-8 -*-
"""翌営業日のストップ高／ストップ安 候補の自動抽出（規格書2.6）。

抽出ロイド君が取ったファイル（JPXクオート・全銘柄・空売り規制_翌日適用 など）を読み、
予想台帳の v3 ルールで候補を並べる。関数名は台帳の「使用した関数名」と同じ
pick_up（ストップ高）／pick_down（ストップ安）。ネット通信はしない（純計算）。

v3ルール（台帳「説明」シートの記載どおり）:
  ストップ高 ① PTSが翌日S高の目前（売買代金1,000万円以上）
            ② S高引け＋PTSで崩れず
            ③ 材料や夜間の商いを伴う上昇        ← 自動化できない（下記）
  ストップ安 ①②は符号を逆にしたもの
            ④ 空売り規制入り＋PTSで戻さず
  r＝（値段−基準値段）÷制限値幅。S高が+1、S安が−1。

自動化できないもの（この関数は出さない。人またはAIの判断が必要）:
  ・③の「材料」（決算・開示の中身の判断）
  ・「・配分」（S高配分で買い注文が残ったか＝株探の引け後記事）
  ・「手動追加」（TOB等の材料で足した銘柄、10銘柄に揃えるための追加）
  ・夜間PTSの約定値（この関数は読まない。JAX_全銘柄_ナイトは値幅の上下限のみ）
    → PTSは日中PTS（全銘柄シート）を使う。PTS区分は「日中」で出す。
    夜間PTSの四本値は Japannext 詳細（jpts）の FSA四本値_夜
    （output/raw/<日付>/pts_Japannext_<相場日>_FSA四本値_夜.csv）にある。

実際の毎日の予想は別ツールの仲良し君（nakayoshikun、v4 ルール・夜間PTS・材料の自動判定込み）が出す。
この関数は画面「候補」での手元確認用で、予想の本番には使っていない。
"""

import datetime as _dt
import io
import re

import pandas as pd

from .pricerange import price_range

# 読むシート名（無ければその条件は評価しない）
SH_QUOTE = "JPXクオート"          # 東証の終値と前日比
SH_QUOTE_ALT = "指標"              # JPXクオートが無いファイルでの同内容シート
SH_PTS = "全銘柄"                  # 日中PTSの値
SH_BAN = "空売り規制_翌日適用"      # 翌日から空売り規制の対象
SH_NOSELL = "制限措置等一覧"        # 日証金の新規売り停止など
SH_LOAN = "貸借取引対象銘柄一覧"    # 制度信用で空売りできる銘柄か

# JAX夜間の銘柄リスト（instruments_night_list.csv ／ JAX_全銘柄_ナイト シート）。
# base_px＝基準値段、max_px／min_px＝その日のストップ高・ストップ安。
# 権利落ち（配当落ち・分割）の日は基準値段が前日終値と違い、値幅が拡大された銘柄もここに反映済み。
# 自前計算（pricerange）より公式のこの値を優先する。
_NIGHT_COLS = {"symbol", "base_px", "max_px", "min_px"}
_SH_NIGHT_HINTS = ("ナイト", "JAX", "night")
# 夜間リストと抽出ファイルが同じ日かの判定。同じ日なら基準値段＝前日終値がほぼ全銘柄で一致する
# （違うのは権利落ち銘柄だけ）。別日のリストを使うと基準値段がまるで違う値になり、
# ありえない候補を「確度◎」で出してしまうため、一致率が低いときは夜間リストを使わない。
NIGHT_MATCH_MIN = 0.80

_EPS = 0.01
# しきい値は、ご自身の台帳（2026/10/8〜10/30・PTSと前日終値がある306件）から逆算した実測値。
#   条件①の行 24件 … sr は +0.910 〜 +1.070（最小0.910）→ 下限 0.90
#   条件②の行 84件 … sr は 0.000 以上（逆行は0件）    → 下限 0（＝崩れていない）
#   条件④の行 69件 … sr は −0.044 以上（わずかな戻りは許容）→ 許容 0.05
# sr＝予想方向にそろえた r（+1＝狙ったストップ値段、マイナス＝逆行）。
NEAR_DEFAULT = 0.90               # ①「ストップ値段の目前」とみなす sr の下限
BACK_TOL_DEFAULT = 0.05           # ②④の「崩れず／戻さず」で許容する逆行の幅
VALUE_MIN_DEFAULT = 10_000_000    # ①の売買代金の下限（1,000万円）
TOP_N_DEFAULT = 10                # 片側の採用数

# 国民の祝日（2026-2027）。予想対象日の既定値を出すためだけに使う。画面で直せる。
_HOLIDAYS = {
    "2026-01-01", "2026-01-12", "2026-02-11", "2026-02-23", "2026-03-20",
    "2026-04-29", "2026-05-03", "2026-05-04", "2026-05-05", "2026-05-06",
    "2026-07-20", "2026-08-11", "2026-09-21", "2026-09-22", "2026-09-23",
    "2026-10-12", "2026-11-03", "2026-11-23", "2026-12-31",
    "2027-01-01", "2027-01-11", "2027-02-11", "2027-02-23", "2027-03-22",
    "2027-04-29", "2027-05-03", "2027-05-04", "2027-05-05",
    "2027-07-19", "2027-08-11", "2027-09-20", "2027-09-23",
    "2027-10-11", "2027-11-03", "2027-11-23", "2027-12-31",
}


def _s(v):
    if v is None:
        return ""
    s = str(v).strip()
    return "" if s.lower() == "nan" else s


def _code(v):
    """証券コードを正規化（5932.0→5932、593a→593A）。"""
    s = "" if v is None else str(v).strip().upper().replace(" ", "")
    if s.endswith(".0"):
        s = s[:-2]
    s = s.split(".")[0]
    return s if re.fullmatch(r"[0-9A-Z]{4,5}", s) else ""


def _f(v):
    if v is None:
        return None
    s = str(v).replace(",", "").replace("円", "").strip()
    if s in ("", "-", "—", "―", "nan", "None", "約定なし", "未取得"):
        return None
    try:
        return float(s)
    except Exception:
        return None


def next_business_day(d):
    """翌営業日（土日と祝日表をスキップ）。祝日表は2026-2027のみ。"""
    try:
        cur = pd.to_datetime(d).date()
    except Exception:
        return ""
    for _ in range(14):
        cur += _dt.timedelta(days=1)
        if cur.weekday() < 5 and cur.isoformat() not in _HOLIDAYS:
            return cur.isoformat()
    return ""


def _sheet(xl, name):
    try:
        return pd.read_excel(xl, sheet_name=name, header=0)
    except Exception:
        return None


def _codes_from_headerless(xl, name, col=0):
    """ヘッダ行が無いシート（空売り規制_翌日適用など）からコード集合を作る。"""
    out = set()
    try:
        df = pd.read_excel(xl, sheet_name=name, header=None)
    except Exception:
        return out
    for v in df.iloc[:, col].tolist():
        c = _code(v)
        if c:
            out.add(c)
    return out


def _loanable_codes(xl):
    """貸借取引対象銘柄一覧から、東証で制度信用の空売りができる銘柄（区分1）を集める。"""
    out = set()
    try:
        df = pd.read_excel(xl, sheet_name=SH_LOAN, header=None)
    except Exception:
        return out
    hdr = None
    for i in range(min(len(df), 10)):                       # 「コード」の見出し行を探す
        row = [str(x) for x in df.iloc[i].tolist()]
        if any(x.strip() == "コード" for x in row):
            hdr = i
            break
    if hdr is None:
        return out
    row = [str(x).strip() for x in df.iloc[hdr].tolist()]
    ci = row.index("コード")
    ti = next((j for j, x in enumerate(row) if x.startswith("貸借銘柄区分（東証")), None)
    for i in range(hdr + 1, len(df)):
        c = _code(df.iat[i, ci])
        if not c:
            continue
        if ti is None or str(df.iat[i, ti]).strip() in ("1", "1.0"):
            out.add(c)
    return out


def _nosell_codes(xl):
    """制限措置等一覧から、新規売りの申込停止中の銘柄を集める。"""
    out = set()
    df = _sheet(xl, SH_NOSELL)
    if df is None:
        return out
    cols = {str(c).strip(): c for c in df.columns}
    cc = cols.get("銘柄コード") or cols.get("コード")
    if not cc:
        return out
    naiyo, sochi = cols.get("実施内容"), cols.get("実施措置")
    for _, r in df.iterrows():
        c = _code(r.get(cc))
        if not c:
            continue
        if naiyo and "新規売り" not in str(r.get(naiyo)):
            continue
        if sochi and "停止" not in str(r.get(sochi)):
            continue
        out.add(c)
    return out


def _night_from_frame(df):
    """symbol/base_px/max_px/min_px を持つ表 → {コード: {base, upper, lower, ...}}"""
    cols = {str(c).strip(): c for c in df.columns}
    if not _NIGHT_COLS <= set(cols):
        return {}
    out = {}
    for _, r in df.iterrows():
        c = _code(r.get(cols["symbol"]))
        base, up, lo = (_f(r.get(cols[k])) for k in ("base_px", "max_px", "min_px"))
        if not c or base is None or base <= 0:
            continue
        out[c] = {"base": base, "upper": up, "lower": lo,
                  "margin_class": _s(r.get(cols.get("margin_class"))),
                  "lot": _f(r.get(cols.get("lot_size")))}
    return out


def load_night(content, filename=None):
    """JAX夜間の銘柄リストを読む（CSVでもxlsxでも可）。失敗したら空で返す。"""
    name = (filename or "").lower()
    try:
        if name.endswith((".xlsx", ".xlsm")):
            xl = pd.ExcelFile(io.BytesIO(content))
            for s in xl.sheet_names:
                got = _night_from_frame(pd.read_excel(xl, sheet_name=s, header=0))
                if got:
                    return got
            return {}
        for enc in ("cp932", "utf-8-sig", "utf-8"):      # JAXのCSVはShift_JIS
            try:
                return _night_from_frame(pd.read_csv(io.BytesIO(content), encoding=enc))
            except UnicodeDecodeError:
                continue
            except Exception:
                return {}
    except Exception:
        return {}
    return {}


def load_sources(content, filename=None, night=None):
    """抽出xlsxを読み、候補抽出に使う材料をまとめて返す。
    night は別途読み込んだJAX夜間の銘柄リスト（無ければ同じxlsx内のシートを探す）。"""
    xl = pd.ExcelFile(io.BytesIO(content))
    names = xl.sheet_names

    qname = SH_QUOTE if SH_QUOTE in names else (SH_QUOTE_ALT if SH_QUOTE_ALT in names else None)
    if not qname:
        raise ValueError(f"「{SH_QUOTE}」シートがありません（このファイルには終値の表が見つかりません）")
    q = _sheet(xl, qname)
    if q is None or q.empty:
        raise ValueError(f"「{qname}」シートが空です")

    qcols = {str(c).strip(): c for c in q.columns}
    need = ("証券コード", "現在値")
    for k in need:
        if k not in qcols:
            raise ValueError(f"「{qname}」に「{k}」列がありません（列: {list(qcols)[:8]}…）")

    quote, base_date = {}, ""
    for _, r in q.iterrows():
        c = _code(r.get(qcols["証券コード"]))
        close = _f(r.get(qcols["現在値"]))
        if not c or close is None or close <= 0:
            continue
        chg = _f(r.get(qcols.get("前日比"))) if "前日比" in qcols else None
        quote[c] = {
            "name": str(r.get(qcols.get("銘柄名"), "") or "").strip(),
            "close": close,
            "prev": (close - chg) if chg is not None else None,   # 前々日終値（②の判定用）
            "chg": chg,
            "market": str(r.get(qcols.get("市場区分"), "") or "").strip(),
            "sector": str(r.get(qcols.get("33業種"), "") or "").strip(),
            "dv": _f(r.get(qcols.get("DV_売買代金推定"))) if "DV_売買代金推定" in qcols else None,
        }
        if not base_date and "日付" in qcols:
            d = r.get(qcols["日付"])
            try:
                base_date = pd.to_datetime(d).date().isoformat()
            except Exception:
                pass

    pts = {}
    p = _sheet(xl, SH_PTS)
    if p is not None and not p.empty:
        pcols = {str(c).strip(): c for c in p.columns}
        if "証券コード" in pcols and "現在値" in pcols:
            for _, r in p.iterrows():
                c = _code(r.get(pcols["証券コード"]))
                price = _f(r.get(pcols["現在値"]))
                if not c or price is None or price <= 0:
                    continue
                vol = _f(r.get(pcols.get("出来高"))) or 0.0
                pts[c] = {"price": price, "volume": vol, "value": price * vol}

    if not night:                                 # 同じxlsxの中にJAX夜間シートがあれば使う
        night = {}
        for s in names:
            if any(h.lower() in s.lower() for h in _SH_NIGHT_HINTS):
                night = _night_from_frame(_sheet(xl, s) or pd.DataFrame())
                if night:
                    break

    # 夜間リストが同じ日のものか確かめる（基準値段＝終値の一致率）
    night_match, night_n, night_ok = None, 0, True
    if night:
        pairs = [(quote[c]["close"], night[c]["base"]) for c in quote if c in night]
        night_n = len(pairs)
        if night_n >= 100:
            hit = sum(1 for cl, b in pairs if abs(cl - b) <= 0.01)
            night_match = round(hit / night_n, 4)
            night_ok = night_match >= NIGHT_MATCH_MIN
        if not night_ok:
            night = {}                            # 別日と判断したら使わない（黙って使う方が危険）

    return {
        "file": filename or "",
        "base_date": base_date,
        "target_date": next_business_day(base_date) if base_date else "",
        "quote_sheet": qname,
        "has_pts": bool(pts),
        "quote": quote,
        "pts": pts,
        "night": night or {},
        "night_match": night_match,              # 基準値段と終値の一致率（Noneは照合できず）
        "night_ok": night_ok,                    # False＝別日と判断して夜間リストを使わなかった
        "night_checked": night_n,
        "ban": _codes_from_headerless(xl, SH_BAN) if SH_BAN in names else set(),
        "nosell": _nosell_codes(xl),
        "loanable": _loanable_codes(xl),
        "sheets": names,
    }


def _eval_one(c, q, pt, src, up, near, vmin, back_tol):
    """1銘柄を評価する。該当条件が無ければ None。"""
    prev_close = q["close"]                     # 台帳の「前日終値」＝抽出日の終値（騰落率の基準）
    ng = (src.get("night") or {}).get(c)
    # 基準値段は公式（JAX夜間）を優先。権利落ちの日は前日終値と違う値になる
    base = ng["base"] if (ng and ng["base"]) else prev_close
    std = price_range(base)
    w = std["制限値幅"]
    if ng and ng["upper"] and ng["lower"]:      # 値幅拡大・特例も反映済みの公式のストップ値段
        stop = ng["upper"] if up else ng["lower"]
    else:
        stop = std["ストップ高"] if up else std["ストップ安"]
    official = bool(ng and ng["upper"] and ng["lower"])
    adj = official and abs(base - prev_close) > _EPS          # 権利落ち等で基準値段が動いた

    price = pt["price"] if pt else None
    value = pt["value"] if pt else None
    # r＝（値段−基準値段）÷制限値幅（台帳「説明」シートの定義。S高が+1、S安が−1）
    r = ((price - base) / w) if (price is not None and w) else None
    sr = None if r is None else (r if up else -r)   # 予想方向にそろえたr（+1＝狙ったストップ値段）

    conds, sheets = [], [src["quote_sheet"]]
    if pt:
        sheets.append(SH_PTS)

    # ① PTSが翌日のストップ値段の目前（売買代金1,000万円以上）
    if sr is not None and value is not None and sr >= near and value >= vmin:
        conds.append("①")

    # ② 当日がストップ引け＋PTSで崩れず（当日の判定は前々日終値を基準にする）
    if q["prev"] is not None and q["prev"] > 0:
        p0 = price_range(q["prev"])
        stop_close = (q["close"] >= p0["ストップ高"] - _EPS) if up \
            else (q["close"] <= p0["ストップ安"] + _EPS)
        if stop_close and (sr is None or sr >= -back_tol):
            conds.append("②")

    # ④ 空売り規制入り＋PTSで戻さず（ストップ安だけ）
    if not up and c in src["ban"] and (sr is None or sr >= -back_tol):
        conds.append("④")
        sheets.append(SH_BAN)

    if not conds:
        return None

    # 確度の素案（◎有力／○そこそこ／△可能性あり）。最終判断は人が行う。
    # 台帳の確度◎は sr 中央値1.000（88%が0.8以上）だったため、srを軸にする。
    s = sr if sr is not None else 0.0
    enough = (value or 0) >= vmin
    if s >= 0.95 and enough:
        conf = "◎"
    elif ("①" in conds and enough) or ("②" in conds and s >= 0.5):
        conf = "○"
    else:
        conf = "△"

    rec = {
        "code": c, "name": q["name"],
        "type": "ストップ高" if up else "ストップ安",
        "pred": "上昇" if up else "下落",
        "date": src["target_date"],
        "prev_close": round(prev_close, 2),
        "base_price": round(base, 2),
        "limit_width": w,
        "stop_price": round(stop, 2),
        "official_stop": official,              # 公式（JAX夜間）のストップ値段を使ったか
        "base_adjusted": adj,                   # 権利落ち等で基準値段≠前日終値
        "pts": None if price is None else round(price, 2),
        "pts_rate": None if price is None else round(price / prev_close - 1, 6),
        "pts_value": None if value is None else int(value),
        "pts_kbn": "日中" if price is not None else "約定なし",
        "r": None if r is None else round(r, 4) + 0.0,        # -0.0 を 0.0 に正規化
        "sr": None if sr is None else round(sr, 4) + 0.0,
        "conds": "".join(conds),
        "conf": conf,
        "market": q["market"], "sector": q["sector"],
        "func": f"pick_{'up' if up else 'down'} {''.join(conds)}（v3）",
        "sheets": "／".join(dict.fromkeys(sheets)),
        "loanable": (c in src["loanable"]) if src["loanable"] else None,
        "nosell": c in src["nosell"],
        "note": "",
    }
    marks = []
    if adj:                                      # 権利落ち等は台帳の書き方に合わせて明記する
        gap = abs(base - prev_close)
        marks.append(f"基準値段{base:,.0f}円（前日終値{prev_close:,.0f}円と異なる。権利落ち等）")
        if gap > w:                              # 値幅を超える差は分割かデータ違い。人の確認が必要
            marks.append("※前日終値との差が制限値幅より大きいです。分割かファイルの日付違いの可能性")
    if official and abs((std["ストップ高"] if up else std["ストップ安"]) - stop) > _EPS:
        marks.append("値幅が標準と違う銘柄（公式のストップ値段を使用）")
    if not up:                                   # 空売りの実行可能性（損益の前提に関わる）
        if rec["loanable"] is False:
            marks.append("制度信用で空売り不可（一般信用の在庫しだい）")
        if rec["nosell"]:
            marks.append("日証金が新規売りの申込停止中")
    rec["note"] = "／".join(marks)
    return rec


def _pick(src, up, opts=None):
    o = opts or {}
    near = float(o.get("near", NEAR_DEFAULT))
    vmin = float(o.get("value_min", VALUE_MIN_DEFAULT))
    back_tol = float(o.get("back_tol", BACK_TOL_DEFAULT))
    top = int(o.get("top_n", TOP_N_DEFAULT))
    skip_etf = o.get("skip_etf", True)

    out = []
    for c, q in src["quote"].items():
        if skip_etf and (not q["market"] or q["sector"] == "その他"):
            continue                              # ETF・REITなど（個別銘柄でないもの）を外す
        rec = _eval_one(c, q, src["pts"].get(c), src, up, near, vmin, back_tol)
        if rec:
            out.append(rec)
    # 並び：srが大きい順（狙ったストップ値段に近い順）→ PTS売買代金が大きい順
    out.sort(key=lambda x: (-(x["sr"] if x["sr"] is not None else -9), -(x["pts_value"] or 0)))
    out = out[:top] if top > 0 else out
    for i, rec in enumerate(out, 1):
        rec["no"] = i
    return out


def pick_up(src, opts=None):
    """ストップ高の候補（台帳の pick_up と同じ役割）。"""
    return _pick(src, True, opts)


def pick_down(src, opts=None):
    """ストップ安の候補（台帳の pick_down と同じ役割）。"""
    return _pick(src, False, opts)


def to_frame(cands):
    """予想台帳に貼れる並びのDataFrameにする（台帳の列順に合わせる）。"""
    rows = []
    for x in cands:
        rows.append({
            "銘柄名": x["name"], "日付": x["date"], "予想": x["pred"], "No": x["no"],
            "コード": x["code"], "前日終値": x["prev_close"], "的中": "", "騰落率": "",
            "結果": "", "予想ストップ値段": x["stop_price"], "PTS": x["pts"],
            "PTS騰落率": x["pts_rate"], "PTS区分": x["pts_kbn"], "備考": x["note"],
            "予想通りになった理由orなぜ外れたか理由": "", "信用信頼度": x["conf"],
            "使用したシート名": x["sheets"], "使用した関数名": x["func"],
            "r": x["r"], "PTS売買代金": x["pts_value"], "条件": x["conds"],
            "市場区分": x["market"], "33業種": x["sector"],
        })
    return pd.DataFrame(rows)
