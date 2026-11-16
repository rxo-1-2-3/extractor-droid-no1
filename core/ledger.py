# -*- coding: utf-8 -*-
"""予想台帳の取り込み・集計（規格書2.5）。

手作りの「ストップ高／ストップ安 予想台帳」xlsx を読み込み、1銘柄＝1行のフラットな
レコードに変換する。あわせて日次の的中率と損益シミュレーションを集計する。

集計ロジックはExcel版（集計シートのCOUNTIFS／シミュレート結果シートのSUMIFS）と同じ。
的中数＝的中が〇/○の行、件数＝的中が空でない行。的中列が空でも騰落率が入っていれば
judge_oneと同じ定義（予想した方向に動いたか）で的中を逆算して補う（古い台帳はストップ高側
だけ的中列を空にする運用があり、放置すると的中率計算からその分が丸ごと抜け落ちるため）。
損益＝前日終値×騰落率×100（ストップ高予想＝買い、ストップ安予想＝空売りで符号反転）。
外部送信・ネット通信はしない。
"""

import io
from datetime import datetime

import pandas as pd

from .pricerange import limit_width, price_range

# 対象シート（分割版を優先。無ければ統合版、それも無ければ先頭シート）
_SHEETS_SPLIT = ("ストップ高予想", "ストップ安予想")
_SHEET_MERGED = "予想記録"

# 列インデックス（0始まり）。日付・タイプは各行に入っている列18/19を正とする。
_C_NAME, _C_DATE_H, _C_PRED, _C_NO, _C_CODE, _C_PREVC, _C_HIT = 0, 1, 2, 3, 4, 5, 6
_C_CHG, _C_RESULT, _C_STOP, _C_PTS, _C_PTSCHG, _C_PTSKBN = 7, 8, 9, 10, 11, 12
_C_MEMO, _C_REASON, _C_CONF, _C_SHEET, _C_FUNC, _C_DATE, _C_TYPE = 13, 14, 15, 16, 17, 18, 19

_HIT_MARKS = ("〇", "○")            # 的中とみなす印
_HEADER_WORDS = ("銘柄名", "コード", "")


def _s(v):
    if v is None:
        return ""
    s = str(v).strip()
    return "" if s.lower() == "nan" else s


def _f(v):
    """数値化。'約定なし'『—』カンマ等は None。"""
    if v is None:
        return None
    s = str(v).replace(",", "").strip()
    if s in ("", "—", "-", "約定なし", "nan", "None", "NaN"):
        return None
    try:
        return float(s)
    except Exception:
        return None


def _code(v):
    """証券コードを正規化（5932.0→5932、5932.T→5932、英字は大文字）。"""
    s = _s(v).upper().replace(" ", "")
    if s.endswith(".0"):
        s = s[:-2]
    return s.split(".")[0].strip()


def _d(v):
    """日付→'YYYY-MM-DD'。失敗時は文字列のまま。"""
    if v is None or (isinstance(v, float) and pd.isna(v)):
        return ""
    try:
        return pd.to_datetime(v).strftime("%Y-%m-%d")
    except Exception:
        return _s(v)


def _is_hit(hit):
    return _s(hit) in _HIT_MARKS


def _judged(hit):
    """件数にカウントする行か（的中が空でない）。"""
    return _s(hit) != ""


def parse(content, filename=None):
    """xlsxバイト列→(records, aggregate)。"""
    xl = pd.ExcelFile(io.BytesIO(content))
    names = xl.sheet_names
    sheets = [s for s in _SHEETS_SPLIT if s in names]
    if not sheets:
        sheets = [_SHEET_MERGED] if _SHEET_MERGED in names else ([names[0]] if names else [])

    recs = []
    for s in sheets:
        df = pd.read_excel(xl, sheet_name=s, header=None)
        for _, row in df.iterrows():
            name = _s(row.get(_C_NAME))
            code = _code(row.get(_C_CODE))
            if name in _HEADER_WORDS or not code or code in _HEADER_WORDS:
                continue
            typ = _s(row.get(_C_TYPE))
            date = _d(row.get(_C_DATE)) or _d(row.get(_C_DATE_H))
            pred = _s(row.get(_C_PRED))
            change = _f(row.get(_C_CHG))
            hit = _s(row.get(_C_HIT))                      # 〇 / × / 空
            if not hit and change is not None:
                # 的中列が空でも騰落率が入っている行がある（古い台帳の名残）。
                # judge_oneと同じ定義（的中＝予想した方向に動いた）で的中を逆算して補う。
                up = (typ == "ストップ高") or (pred == "上昇")
                if typ in ("ストップ高", "ストップ安") or pred in ("上昇", "下落"):
                    hit = "〇" if ((up and change > 0) or (not up and change < 0)) else "×"
            recs.append({
                "date": date,
                "type": typ,                               # ストップ高 / ストップ安
                "pred": pred,                               # 上昇 / 下落（見出し行のみのこと有）
                "name": name,
                "code": code,
                "prev_close": _f(row.get(_C_PREVC)),
                "hit": hit,                                # 〇 / × / 空（空の場合は騰落率から逆算）
                "change": change,                           # 騰落率（小数）
                "result": _s(row.get(_C_RESULT)),          # S高引け / 一時S安 / —
                "stop_price": _f(row.get(_C_STOP)),
                "pts": _f(row.get(_C_PTS)),
                "pts_change": _f(row.get(_C_PTSCHG)),
                "pts_kbn": _s(row.get(_C_PTSKBN)),         # 日中 / 夜間
                "reason": _s(row.get(_C_REASON)),
                "conf": _s(row.get(_C_CONF)),              # ◎ / ○ / △
                "sheet_used": _s(row.get(_C_SHEET)),
                "func_used": _s(row.get(_C_FUNC)),
            })

    # 分割版と統合版が重なる場合に備え (日付,コード,タイプ) で重複排除
    seen, uniq = set(), []
    for r in recs:
        k = (r["date"], r["code"], r["type"])
        if k in seen:
            continue
        seen.add(k)
        uniq.append(r)
    return uniq, aggregate(uniq)


def aggregate(recs):
    """日次と全体の的中率・損益を集計する。"""
    by_date = {}
    for r in recs:
        d = r["date"] or "（日付なし）"
        up = (r["type"] == "ストップ高") or (r["pred"] == "上昇")
        b = by_date.setdefault(d, {"date": d, "up_hit": 0, "up_n": 0, "down_hit": 0,
                                   "down_n": 0, "pnl_buy": 0.0, "pnl_short": 0.0})
        if _judged(r["hit"]):
            if up:
                b["up_n"] += 1
                b["up_hit"] += 1 if _is_hit(r["hit"]) else 0
            else:
                b["down_n"] += 1
                b["down_hit"] += 1 if _is_hit(r["hit"]) else 0
        pc, chg = r["prev_close"], r["change"]
        if pc is not None and chg is not None:
            pl = pc * chg * 100.0                  # 100株
            if up:
                b["pnl_buy"] += pl                 # 買い：上がれば＋
            else:
                b["pnl_short"] += -pl              # 空売り：下がれば＋

    days = []
    for d in sorted(by_date):
        b = by_date[d]
        n = b["up_n"] + b["down_n"]
        hit = b["up_hit"] + b["down_hit"]
        b["n"] = n
        b["hit"] = hit
        b["rate"] = round(hit / n, 4) if n else None
        b["pnl"] = round(b["pnl_buy"] + b["pnl_short"])
        days.append(b)

    tot_n = sum(x["n"] for x in days)
    tot_hit = sum(x["hit"] for x in days)
    rbands = r_bands(recs)
    overall = {
        "n": tot_n, "hit": tot_hit,
        "rate": round(tot_hit / tot_n, 4) if tot_n else None,
        "pnl": round(sum(x["pnl"] for x in days)),
        "up_n": sum(x["up_n"] for x in days), "up_hit": sum(x["up_hit"] for x in days),
        "down_n": sum(x["down_n"] for x in days), "down_hit": sum(x["down_hit"] for x in days),
        "n_days": len(days),
    }
    return {"days": days, "overall": overall, "rbands": rbands}


# sr＝予想方向にそろえた r（+1＝狙ったストップ値段、マイナス＝逆行）の帯
_RBANDS = ((0.8, 9.9, "0.8以上（ストップ値段の目前）"), (0.5, 0.8, "0.5〜0.8"),
           (0.2, 0.5, "0.2〜0.5"), (0.0, 0.2, "0〜0.2"), (-9.9, 0.0, "マイナス（PTSが逆行）"))


def r_bands(recs):
    """予想を出したときのPTSの位置（sr）ごとに、実際の的中率を集計する。

    sr＝（PTS−前日終値）÷制限値幅を予想方向にそろえた値。台帳の「過去の〜は○件中○件が〇」と
    同じ考え方で、r が高いほど当たっているかを自分の記録から確かめるための表。"""
    out = []
    rows = []
    for r in recs:
        pc, pts = r["prev_close"], r["pts"]
        if not pc or pc <= 0 or pts is None or not _judged(r["hit"]):
            continue
        w = limit_width(pc)
        if not w:
            continue
        rr = (pts - pc) / w
        up = (r["type"] == "ストップ高") or (r["pred"] == "上昇")
        rows.append(((rr if up else -rr), _is_hit(r["hit"])))
    for lo, hi, label in _RBANDS:
        sel = [h for sr, h in rows if lo <= sr < hi]
        if not sel:
            continue
        hit = sum(1 for h in sel if h)
        out.append({"band": label, "lo": lo, "hi": None if hi > 9 else hi,
                    "n": len(sel), "hit": hit, "rate": round(hit / len(sel), 4)})
    return out


# ══════════════════════════════════════════════════════════════════════════
#  取引後の自動判定（的中・騰落率・結果）
#  ルールは台帳の「説明」シートと同じ：
#   的中   〇＝予想した方向に動いた（S高予想で騰落率＋、S安予想で騰落率−）／×＝逆方向か0%
#   騰落率 当日終値 ÷ 前日終値 − 1（大引け後の確定終値）
#   結果   S高引け／一時S高／S安引け／一時S安／—。予想側のストップ値段は台帳の
#          「予想ストップ値段」を正とする（値幅拡大・権利落ちを反映済みのため）
#  株価はローカルDB（prices：Yahoo／JPX公式の4本値）から引く。ネット通信はしない。
#  元ファイルは変えず、空欄だけ埋めた新しいブックを返す。記入済みの行は検算に使う。
# ══════════════════════════════════════════════════════════════════════════

_JUDGE_SHEETS = ("予想記録", "ストップ高予想", "ストップ安予想")
_SIM_SHEET = "シミュレート結果"
FINAL_CUTOFF = "15:45:00"   # 東証の大引け15:30＋余裕。これより後に取得した日足だけを確定値とする
_EPS = 0.01                  # 円。ストップ値段ちょうどの判定誤差


def _is_final(date, updated_at, now):
    """その日足が大引け後に取得された確定値か。(確定か, 注記)"""
    today = now.date().isoformat()
    if not date or date > today:
        return False, "未来の日付です"
    if not updated_at:
        if date < today:
            return True, "取得時刻が不明のため、過去日の値を確定値として扱いました"
        return False, "取得時刻が不明（当日分は確定か判断できません）"
    try:
        ua = datetime.fromisoformat(str(updated_at)[:19])
    except Exception:
        return (date < today), "取得時刻が読めません"
    if ua >= datetime.fromisoformat(f"{date}T{FINAL_CUTOFF}"):
        return True, ""
    return False, f"大引け前（{ua:%m/%d %H:%M}）に取得した途中の値です"


def _touch_session(bar, up, down, ev):
    """前場・後場の高安を持つ日足（JPX日報stq）のとき、ストップに触った立会を書く。
    前場/後場の値が無い株価元（DBの日足など）では何も返さない。"""
    if not bar or "前場高値" not in bar:
        return ""
    out = []
    for label, hk, lk in (("前場", "前場高値", "前場安値"), ("後場", "後場高値", "後場安値")):
        h, l = _f(bar.get(hk)), _f(bar.get(lk))
        hits = []
        if any("S高" in e for e in ev) and h is not None and h >= up - _EPS:
            hits.append("S高")
        if any("S安" in e for e in ev) and l is not None and l <= down + _EPS:
            hits.append("S安")
        if hits:
            out.append(f"{label}に{'・'.join(hits)}")
    return "／".join(out) + "（公式の前場後場別4本値で判定）" if out else ""


def judge_one(typ, prev_close, stop, bar, date, now):
    """1銘柄・1日分を判定する。status: ok／check(要確認)／pending(確定前)／missing(株価なし)／skip"""
    j = {"status": "", "hit": "", "change": None, "result": "", "note": "",
         "open": None, "high": None, "low": None, "close": None, "source": ""}
    if typ not in ("ストップ高", "ストップ安"):
        j.update(status="skip", note="予想の種類（ストップ高／ストップ安）が読めません")
        return j
    if not prev_close or prev_close <= 0:
        j.update(status="skip", note="前日終値が空です")
        return j
    if not bar or _f(bar.get("close")) is None:
        j.update(status="missing", note="株価DBにこの日の4本値がありません")
        return j
    o, h, l, c = (_f(bar.get(k)) for k in ("open", "high", "low", "close"))
    j.update(open=o, high=h, low=l, close=c, source=_s(bar.get("source")) or "?")
    final, why = _is_final(date, bar.get("updated_at"), now)
    if not final:
        j.update(status="pending", note=why)
        return j

    up_side = typ == "ストップ高"
    chg = c / prev_close - 1
    hit = "〇" if ((up_side and chg > 0) or (not up_side and chg < 0)) else "×"

    std = price_range(prev_close)
    if up_side:
        up = stop if stop else std["ストップ高"]
        down = std["ストップ安"]
        nonstd = bool(stop) and abs(stop - std["ストップ高"]) > _EPS
    else:
        down = stop if stop else std["ストップ安"]
        up = std["ストップ高"]
        nonstd = bool(stop) and abs(stop - std["ストップ安"]) > _EPS

    closing = "S高引け" if c >= up - _EPS else ("S安引け" if c <= down + _EPS else "")
    ev = []                                   # 台帳の書き方：一時○○ を先、引けを後（例 一時S高・S安引け）
    if closing != "S高引け" and h is not None and h >= up - _EPS:
        ev.append("一時S高")
    if closing != "S安引け" and l is not None and l <= down + _EPS:
        ev.append("一時S安")
    if closing:
        ev.append(closing)
    res = "・".join(ev) if ev else "—"

    notes, status = ([why] if why else []), "ok"
    # JPX日報(stq)は前場・後場の高安が別に載っているので、ストップに触った立会を書く。
    #  結果（res）の書き方は台帳の形式のままにして、立会は注記に足すだけにする。
    sess = _touch_session(bar, up, down, ev)
    if sess:
        notes.append(sess)
    hi = max(x for x in (h, c) if x is not None)
    lo = min(x for x in (l, c) if x is not None)
    # 値幅の外の値段はありえない → 分割調整・日付ズレ・値幅拡大の記入漏れを疑う
    if up_side and hi > up + _EPS:
        status = "check"
        notes.append(f"高値{hi:g}が予想ストップ値段{up:g}を超えています（前日終値の記入違い・分割調整・日付ズレ・値幅拡大の可能性）")
    if not up_side and lo < down - _EPS:
        status = "check"
        notes.append(f"安値{lo:g}が予想ストップ値段{down:g}を下回っています（前日終値の記入違い・分割調整・日付ズレ・値幅拡大の可能性）")
    if nonstd:
        notes.append("値幅が標準と違う銘柄（拡大・権利落ち等）。予想側は予想ストップ値段で判定")
        if (up_side and "S安" in res) or (not up_side and "S高" in res):
            status = "check"
            notes.append("反対側のストップ判定は標準値幅で計算したため要確認")
    elif (up_side and lo < down - _EPS) or (not up_side and hi > up + _EPS):
        status = "check"
        notes.append("反対側の値段が値幅の外です（前日終値の記入違い・分割調整・日付ズレの可能性）")

    j.update(status=status, hit=hit, change=chg, result=res, note="；".join(notes))
    return j


def _norm_res(v):
    s = _s(v).replace("-", "—").replace("－", "—").replace("―", "—")
    return s or ""


def _iter_ledger_rows(ws):
    """予想記録系シートのデータ行を (行番号, 銘柄名, コード, 日付, 種類) で返す。
    日付・種類はS/T列を正とし、無ければ見出しブロック内のB/C列を引き継ぐ。"""
    cur_date, cur_typ = "", ""
    for r in range(1, ws.max_row + 1):
        name = _s(ws.cell(r, 1).value)
        if name == "銘柄名":                      # 見出し行
            cur_date, cur_typ = "", ""
            continue
        bval = ws.cell(r, 2).value
        if bval not in (None, ""):
            d = _d(bval)
            if d[:4].isdigit():
                cur_date = d
        pred = _s(ws.cell(r, 3).value)
        if pred in ("上昇", "下落"):
            cur_typ = "ストップ高" if pred == "上昇" else "ストップ安"
        code = _code(ws.cell(r, 5).value)
        if not name or not code or code == "コード":
            continue
        date = _d(ws.cell(r, 19).value) or cur_date
        typ = _s(ws.cell(r, 20).value) or cur_typ
        yield r, name, code, date, typ


def _empty(cell):
    return cell.value is None or (isinstance(cell.value, str) and cell.value.strip() == "")


# ══════════════════════════════════════════════════════════════════════════
#  入力前の自動補完（前日終値をローカルDBから埋める）
#  判定（judge）は「取引が終わったあと」の的中・騰落率・結果を埋める。
#  prefill は「予想を立てる時点」で、銘柄名・コード・日付・種類は自分で入れた台帳の
#  前日終値（F列）だけを、ローカルDBの日足（prices）から埋める。
#  PTS・PTS騰落率・PTS区分はDBに持たない（抽出した瞬間の値のため）ので埋められない。
#  予想ストップ値段は空欄のままでよい（judge_oneが標準の値幅制限で自動計算する）。
# ══════════════════════════════════════════════════════════════════════════

def prefill(content, get_prev_close, write=True):
    """台帳xlsxの前日終値（空欄の行だけ）をDBから自動で埋める。

    get_prev_close(code, date) -> (前日の日付, 前日終値) | None。dateはYYYY-MM-DD
    （予想対象日）で、「前日」はその直前の営業日を指す（呼び出し側がDBから解決する）。
    戻り値: (summary, items, 書き戻し済みブックのbytes or None)"""
    import openpyxl
    wb = openpyxl.load_workbook(io.BytesIO(content))
    sheets = [s for s in _JUDGE_SHEETS if s in wb.sheetnames]
    items = []

    for s in sheets:
        ws = wb[s]
        for r, name, code, date, typ in _iter_ledger_rows(ws):
            fc = ws.cell(r, 6)   # 前日終値
            it = {"sheet": s, "row": r, "name": name, "code": code, "date": date,
                  "type": typ, "status": "", "filled": False,
                  "prev_date": None, "prev_close": None, "note": ""}
            if not _empty(fc):
                it.update(status="skip", note="既に入力済み（上書きしません）")
            elif not code or not date or not date[:4].isdigit():
                it.update(status="skip", note="コードか日付（S列）が読めません")
            else:
                got = get_prev_close(code, date)
                if not got or not got[1]:
                    it.update(status="missing",
                               note="DBにこの銘柄の前日分の株価がありません（一括DLで取得してください）")
                else:
                    prev_date, prev_close = got
                    it.update(status="ok", filled=True, prev_date=prev_date, prev_close=prev_close)
                    if write:
                        fc.value = round(float(prev_close), 2)
                        fc.number_format = "#,##0"
            items.append(it)

    summary = {
        "total": len(items),
        "filled": sum(1 for i in items if i["filled"]),
        "skip_existing": sum(1 for i in items if i["status"] == "skip"),
        "missing": sum(1 for i in items if i["status"] == "missing"),
        "missing_codes": sorted({i["code"] for i in items if i["status"] == "missing"}),
        "note": "PTS・PTS騰落率・PTS区分はDBに保存していないため自動入力できません"
                "（抽出直後の値のみ。候補抽出（/candidates）を使うとPTSも自動で埋まります）。"
                "予想ストップ値段は空欄のままで構いません（判定時に標準の値幅制限で自動計算します）。",
    }
    out = None
    if write and summary["filled"]:
        buf = io.BytesIO()
        wb.save(buf)
        out = buf.getvalue()
    return summary, items, out


def judge(content, get_bar, now=None, write=True):
    """台帳xlsxを判定する。get_bar(code, date)→{open,high,low,close,updated_at,source}|None
    戻り値: (summary, items, 書き戻し済みブックのbytes or None)"""
    import openpyxl
    now = now or datetime.now()
    wb = openpyxl.load_workbook(io.BytesIO(content))        # 数式・書式を保ったまま読む
    sheets = [s for s in _JUDGE_SHEETS if s in wb.sheetnames]
    results, filled_keys = {}, set()

    for s in sheets:
        ws = wb[s]
        h_fmt = None
        for r, name, code, date, typ in _iter_ledger_rows(ws):
            gc, hc, ic = ws.cell(r, 7), ws.cell(r, 8), ws.cell(r, 9)
            if not _empty(hc) and hc.number_format != "General":
                h_fmt = hc.number_format                     # 騰落率の表示形式（%）を引き継ぐ
            key = (date, code, typ)
            if key not in results:
                prev_close = _f(ws.cell(r, 6).value)
                j = judge_one(typ, prev_close, _f(ws.cell(r, 10).value),
                              get_bar(code, date), date, now)
                j.update(date=date, code=code, name=name, type=typ, prev_close=prev_close,
                         existing={"hit": _s(gc.value), "change": _f(hc.value),
                                   "result": _norm_res(ic.value)},
                         diff=[], filled=False)
                ex = j["existing"]
                if j["status"] == "ok":                      # 記入済みの行は検算
                    if ex["hit"] and ex["hit"].replace("○", "〇") != j["hit"]:
                        j["diff"].append("的中")
                    if ex["change"] is not None and abs(ex["change"] - j["change"]) > 0.0005:
                        j["diff"].append("騰落率")
                    if ex["result"] and ex["result"] != j["result"]:
                        j["diff"].append("結果")
                results[key] = j
            j = results[key]
            if write and j["status"] == "ok":
                wrote = False
                if _empty(gc):
                    gc.value = j["hit"]; wrote = True
                if _empty(hc):
                    hc.value = j["change"]                   # 丸めない（元台帳と同じ精度＝損益の端数ズレ防止）
                    if hc.number_format == "General" and h_fmt:
                        hc.number_format = h_fmt
                    wrote = True
                if _empty(ic):
                    ic.value = j["result"]; wrote = True
                if wrote:
                    filled_keys.add(key)

    # シミュレート結果の明細（行があって空欄のものだけ埋める。行の追加はしない）
    if write and _SIM_SHEET in wb.sheetnames:
        ws = wb[_SIM_SHEET]
        hr = next((r for r in range(1, min(ws.max_row, 80) + 1)
                   if _s(ws.cell(r, 1).value) == "銘柄名" and _s(ws.cell(r, 5).value) == "コード"), None)
        if hr:
            for r in range(hr + 1, ws.max_row + 1):
                code = _code(ws.cell(r, 5).value)
                key = (_d(ws.cell(r, 2).value), code, _s(ws.cell(r, 3).value))
                j = results.get(key)
                if not code or not j or j["status"] != "ok":
                    continue
                fills = {6: j["hit"], 7: "買い" if j["type"] == "ストップ高" else "空売り",
                         8: j["prev_close"], 9: j["open"], 10: j["close"], 11: 100}
                wrote = False
                for col, val in fills.items():
                    cell = ws.cell(r, col)
                    if _empty(cell) and val is not None:
                        cell.value = val; wrote = True
                for col, f in ((12, '=IF(G{r}="空売り",H{r}-J{r},J{r}-H{r})*K{r}'),
                               (13, '=IF(H{r}*K{r}=0,"",L{r}/(H{r}*K{r}))'),
                               (14, '=IF(I{r}="","",IF(G{r}="空売り",I{r}-J{r},J{r}-I{r})*K{r})')):
                    cell = ws.cell(r, col)
                    if _empty(cell) and wrote:
                        cell.value = f.format(r=r)           # 元ブックと同じ式
                if wrote:
                    filled_keys.add(key)

    items = list(results.values())
    for j in items:
        j["filled"] = (j["date"], j["code"], j["type"]) in filled_keys
    cnt = lambda st: sum(1 for j in items if j["status"] == st)
    with_existing = [j for j in items if j["status"] == "ok"
                     and (j["existing"]["hit"] or j["existing"]["change"] is not None
                          or j["existing"]["result"])]
    # 取得が必要なのは「判定欄が空で、株価が無い／確定前」の行だけ（記入済みの検算はDBにある分で行う）
    need = [j for j in items if j["status"] in ("missing", "pending")
            and not (j["existing"]["hit"] or j["existing"]["change"] is not None
                     or j["existing"]["result"])]
    summary = {
        "total": len(items), "ok": cnt("ok"), "check": cnt("check"),
        "pending": cnt("pending"), "missing": cnt("missing"), "skip": cnt("skip"),
        "filled": len(filled_keys),
        "verified": len(with_existing),
        "verified_diff": sum(1 for j in with_existing if j["diff"]),
        "verify_skipped": sum(1 for j in items if j["status"] in ("missing", "pending")
                              and (j["existing"]["hit"] or j["existing"]["change"] is not None
                                   or j["existing"]["result"])),     # 記入済みだが株価が無く検算できず
        "missing_blank": sum(1 for j in need if j["status"] == "missing"),   # 空欄なのに株価なし
        "pending_blank": sum(1 for j in need if j["status"] == "pending"),   # 空欄なのに確定前
        "fetch_codes": sorted({j["code"] for j in need}),
        "fetch_from": min((j["date"] for j in need if j["date"]), default=""),
        "cutoff": FINAL_CUTOFF[:5],
    }
    out = None
    if write and filled_keys:
        try:
            wb.calculation.fullCalcOnLoad = True             # 開いたときExcelが数式を再計算
        except Exception:
            pass
        buf = io.BytesIO()
        wb.save(buf)
        out = buf.getvalue()
    return summary, items, out
