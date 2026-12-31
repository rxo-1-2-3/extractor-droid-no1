# -*- coding: utf-8 -*-
"""当日の4本値を TradingView から1回で取る（一括「ストップ予想 大引け後」の JPX株価情報の前段）。

JPX株価情報は1銘柄1リクエストなので、内国株 約3,700銘柄で約130〜150分かかる。TradingView は全銘柄が1回で返る。
取れた銘柄は TradingView、取れない銘柄（その日に商いが無い・載っていない）だけ JPX株価情報で今までどおり取る。

2026-12-31 に確かめたこと：
  - 東証の日報（stq、2026-12-29）と TradingView の同じ日の足を比べ、始値・高値・安値・終値は 3,741銘柄、
    前日比は 3,708銘柄の全部が一致。売買高も同じ（日報は千株単位）
  - TradingView に本当の売買代金は無い。Value.Traded は 売買高×終値、VWAP は (高値+安値+終値)÷3。
    売買高×(高値+安値+終値)÷3 で見積もると、日報の VWAP×売買高 との差は中央値 0.12%・95% の銘柄で 0.8% 以内
  - 日足の履歴・信用残・投資指標は、この取得では取れない。週の最後の営業日に JPX株価情報を全銘柄取る（full_due）

使わない（＝全銘柄を JPX で取る。今までどおり）のは：
  設定 jpxquote_tv_first がオフ／証券コードを指定したとき／週の最後の営業日／大引けの値が出そろう前／
  相場日が違う／取れた銘柄が少ない／JPX と突き合わせた銘柄が合わない／TradingView に断られた
"""
import json
import os
import time
from datetime import date, datetime, timedelta

import pandas as pd

from . import tvscan
from .bulk import _save_raw

COLUMNS = ["name", "type", "exchange", "open", "high", "low", "close", "change_abs", "change", "volume",
           "market_cap_basic", tvscan.DATE_COLUMN]
SOURCE_COL = "取得元"
CLOSE_READY = (15, 55)          # 大引け 15:30 ＋ TradingView の20分遅れ ＋ 余裕5分
MIN_TARGET = 1000               # 対象がこれより少なければ使わない（JPX だけで足りる）
MIN_COVER = 0.8                 # 対象のうち、これだけ取れなければ信用しない
SAMPLES = 10                    # JPX と突き合わせる銘柄の数
FULL_EVERY_DAYS = 8             # 週の最後の営業日を逃したとき、これだけ空いたら全銘柄を JPX で取る


# ── 週に1回、日足・信用残・投資指標のために全銘柄を JPX で取る ─────────────────────
def _full_path():
    from . import chunk
    return os.path.join(chunk.RESUME_DIR, "jpxquote_full.json")


def _last_full():
    try:
        with open(_full_path(), encoding="utf-8") as f:
            return date.fromisoformat(json.load(f)["day"])
    except (OSError, ValueError, KeyError, TypeError):
        return None


def note_full(day):
    """全銘柄を JPX で取り終えた日（初めて TradingView を使った日も、数え始めとして）を残す。"""
    try:
        os.makedirs(os.path.dirname(_full_path()), exist_ok=True)
        with open(_full_path(), "w", encoding="utf-8") as f:
            json.dump({"day": str(day)}, f)
    except OSError:
        pass


def full_due(day):
    """day（相場日）は、全銘柄を JPX で取る日か。"""
    from .utils import is_business_day
    nxt = day + timedelta(days=1)
    while not is_business_day(nxt):
        nxt += timedelta(days=1)
    if nxt.isocalendar()[:2] != day.isocalendar()[:2]:
        return True
    last = _last_full()
    return last is not None and (day - last).days >= FULL_EVERY_DAYS


# ── 取る ────────────────────────────────────────────────────────────
def _num(v):
    return v if isinstance(v, (int, float)) and not isinstance(v, bool) and v == v else None


def _text(v):
    """4860.0 → "4860"、0.1 の誤差（1.8000000000000114）を落とす。JPX の列と同じく文字で持つ。"""
    return "" if v is None else f"{round(v, 2):.2f}".rstrip("0").rstrip(".")


def rows(data, day, names):
    """応答の data → {コード: JPX株価_現在値 と同じ列の行}。東証の株で、day に商いがあり、値がそろったものだけ。

    names は銘柄マスター {コード: (銘柄名, 市場区分, 業種)}。TradingView には市場区分・33業種が無い。"""
    out = {}
    for item in data:
        r = dict(zip(COLUMNS, item.get("d") or []))
        code = str(r.get("name") or "")
        if r.get("exchange") != "TSE" or r.get("type") != "stock" or code not in names \
                or tvscan.business_day(r.get(tvscan.DATE_COLUMN)) != day:
            continue
        o, h, lo, c, chg, vol = (_num(r.get(k)) for k in ("open", "high", "low", "close", "change_abs", "volume"))
        if None in (o, h, lo, c, chg, vol) or not (0 < lo <= min(o, c) <= max(o, c) <= h) or vol <= 0:
            continue                                      # 新規上場の初日（前日比が無い）などは JPX で取る
        name, market, sector = names[code]
        cap = _num(r.get("market_cap_basic"))
        out[code] = {
            "証券コード": code, "銘柄名": name, "市場区分": market, "業種": sector,
            "日付": day.replace("-", "/"), "現在値": _text(c), "現在値時刻": "15:30",
            "始値": _text(o), "高値": _text(h), "安値": _text(lo),
            "前日終値": _text(c - chg), "前日比": _text(chg), "前日比率": _text(_num(r.get("change"))),
            "売買高": str(round(vol)), "売買代金": str(round(vol * (h + lo + c) / 3)),
            "時価総額": "" if cap is None else str(round(cap)), SOURCE_COL: "TradingView"}
    return out


def _names():
    from . import store
    with store._LOCK, store._conn() as c:
        got = c.execute("SELECT code,name,market,sector33 FROM stocks").fetchall()
    return {str(r[0]): (r[1] or "", store.market_key(r[2]), r[3] or "") for r in got}


def _same(row, rec):
    """JPX の応答 rec と、4本値・前日比が同じか。日付が違う・値が無いときは None（比べられない）。"""
    if str(rec.get("ZXD") or "") != row["日付"]:
        return None
    pairs = (("現在値", "DPP"), ("始値", "DOP"), ("高値", "DHP"), ("安値", "DLP"), ("前日終値", "PRP"))
    try:
        return all(abs(float(row[k]) - float(str(rec[j]).replace(",", ""))) < 0.011 for k, j in pairs)
    except (KeyError, ValueError):
        return None


def _check(job, got, fetch, sleep):
    """TradingView の値を JPX の値と突き合わせる → (使ってよいか, 突き合わせに使った銘柄)。"""
    codes = sorted(got)
    picks = [codes[len(codes) * i // SAMPLES] for i in range(SAMPLES)]
    same = diff = 0
    for code in picks:
        if job.stop_flag.is_set():
            break
        try:
            rec = fetch(code)
        except RuntimeError as e:                         # 403・429。JPX に断られているなら TradingView の分だけでも使う
            job.log("warn", f"TradingView：JPX との突き合わせができませんでした（{e}）")
            break
        except Exception as e:                            # noqa: BLE001  1銘柄の失敗で全体を止めない
            job.log("warn", f"  {code}：突き合わせの取得に失敗（{e}）")
            rec = None
        ok = _same(got[code], rec) if rec else None
        same, diff = same + (ok is True), diff + (ok is False)
        if ok is False:
            job.log("warn", f"  {code}：TradingView と JPX の値が違います")
        time.sleep(sleep)
    job.log("info", f"TradingView：JPX と {same + diff} 銘柄を突き合わせ、{same} 銘柄が一致")
    return diff == 0, picks


def fetch(job, opts, tickers, fetch_jpx, sleep, now=None):
    """当日の4本値を TradingView で取る → ({コード: 行}, JPX でも取る銘柄)。使わないときは ({}, tickers)。

    fetch_jpx(code) は JPX株価情報の1銘柄の取得（応答のレコードを返す）。"""
    day, now = opts.get("want_day") or "", now or datetime.now()
    if not opts.get("jpxquote_tv_batch") or not opts.get("jpxquote_tv_first", True) or not day \
            or len(tickers) < MIN_TARGET:
        return {}, tickers

    def usual(why, level="warn"):
        job.log(level, f"TradingView：{why}。今までどおり、全銘柄を JPX で取ります")
        return {}, tickers

    if full_due(date.fromisoformat(day)):
        return usual("今日は日足・信用残・投資指標もそろえる日です（週に1回）", "info")
    if day == now.date().isoformat() and (now.hour, now.minute) < CLOSE_READY:
        return usual("大引けの値がまだ出そろっていません（15:55 から使えます）")
    try:
        query = {"columns": COLUMNS, "range": [0, 10000], "sort": {"sortBy": "name", "sortOrder": "asc"}}
        raw = tvscan.post_scan("japan", query)
        data = json.loads(raw.decode("utf-8")).get("data") or []
        got = rows(data, day, _names())
    except Exception as e:                                # noqa: BLE001  断られた・形が変わった。いつもの取り方に戻す
        return usual(f"取れませんでした（{e}）")
    want = set(tickers)
    got = {c: r for c, r in got.items() if c in want}
    if len(got) < len(tickers) * MIN_COVER:
        return usual(f"{day} の値があるのは {len(got):,} 銘柄だけです（対象 {len(tickers):,}）")
    ok, picks = _check(job, got, fetch_jpx, sleep)
    if not ok:
        return usual("JPX と値が違う銘柄がありました")
    if _last_full() is None:
        note_full(day)
    for c in picks:                                       # 突き合わせた銘柄は JPX の値を使う
        got.pop(c)
    # 応答そのまま（.json）と、使う銘柄を JPX株価_現在値 と同じ列名にした表（.csv。仲良し君が読む）
    sheet = f"日本株_{day.replace('-', '')}"
    csv = pd.DataFrame(list(got.values())).to_csv(index=False).encode("utf-8-sig")
    for ext, body in ((".json", raw), (".csv", csv)):
        _save_raw("tvquote", sheet, ext, body, len(got), source_url=tvscan.SCAN_URL % "japan",
                  market_date=day, market_date_from="中身の相場日（time_business_day）")
    rest = [t for t in tickers if t not in got]
    job.log("success", f"TradingView：{len(got):,} 銘柄の {day} の4本値を取りました。残りの {len(rest):,} 銘柄を JPX で取ります"
                       "（売買代金は 売買高×平均値段 の見積もり）")
    return got, rest
