# -*- coding: utf-8 -*-
"""TradingView 全ジャンル（tvall モード）。専用の画面（/tradingview）で選んだ項目を取る。

取得先：scanner.tradingview.com/<入口>/scan（tvscan・tvfx と同じ公開API・キー不要）。
項目の一覧：core/data/tv_fields.json（10ジャンル・1,298種類。2026-12-30 に本物で値があると確かめたもの）。

選び方（設定 tvall_select）は4つ：
  preset … おすすめ5つ（PRESETS）   genre … ジャンルごとにまとめてオン・オフ（項目は全部）
  custom … 1項目ずつ。3つまで覚える  all   … 全部のジャンルの全部の項目

取り方：
  1. ジャンルごとに、記号の一覧を1回で取る
  2. 記号 ROWS 件 × 項目 FIELDS 個ずつ取り、記号で突き合わせる（値の順番に頼らない）
  1.5秒の間隔・403/429 での停止は tvscan.post_scan が守る。止まったときも、取れた分は書き出す

書き出し：
  - 全部で XLSX_CELLS マスまでは、ほかのモードと同じ1冊（ジャンルごとに1シート）
  - それより多いときは、CSV をジャンルごとに1つ入れた zip。表をメモリに持たず、取りながら書く
    （全部の国の株は約5,200万マスあり、Excel では開けない）
  - 原本の JSON は残さない。同じ中身をもう一度書くだけで、全部だと数GBになるため

tv_screener・統合マスターには入れない（株の値は、これまでどおり tvscan が入れる）。
"""
import csv
import io
import json
import os
import re
import zipfile
from datetime import datetime, timedelta, timezone
from functools import lru_cache

import pandas as pd

from . import manifest, store, tvfind, tvfx, tvscan

DATA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "tv_fields.json")
JST = timezone(timedelta(hours=9))
ROWS, FIELDS = 1000, 400
XLSX_CELLS = 3_000_000
MAX_ROWS = 100_000
SECONDS_PER_CALL = 1.8                    # 見込みの時間を出すため（1.5秒の間隔＋応答。2026-12-28 の実測は1.6秒）
SLOTS = ("1", "2", "3")
SCOPES = {"japan": "日本", "us": "アメリカ", "japan_us": "日本とアメリカ", "world": "全ての国"}
OPTION_DEFAULT = "SP:SPX,NASDAQ:NDX"
LEAD = ["シンボル", "市場", "コード", "名前", "相場日"]   # どの表でも左に付ける
_IN_LEAD = ("description", tvscan.DATE_COLUMN)

_BASIC = ["値段", "騰落率"]
PRESETS = {
    "p1": {"label": "日本株の基本", "note": "値段・出来高・割安さ・配当。毎日の確認に",
           "genres": {"stock": _BASIC + ["出来高・売買代金", "割安さ", "配当・自社株買い", "銘柄の情報"]}},
    "p2": {"label": "急騰・急落さがし", "note": "勢い・値幅・高値安値・ローソク足の形",
           "genres": {"stock": _BASIC + ["期間の高値・安値", "平均線", "売買の勢い", "値幅・帯", "ローソク足の形",
                                         "総合判定", "出来高・売買代金"]}},
    "p3": {"label": "決算とアナリスト", "note": "予想・決算日・売上・利益・財務",
           "genres": {"stock": ["値段", "アナリスト・予想", "決算の日程", "売上・利益", "利益率・効率", "財務・安全性",
                                "キャッシュフロー・設備投資", "1株あたり", "割安さ"]}},
    "p4": {"label": "世界の相場", "note": "為替・先物・指数・国債・コイン。朝の確認に",
           "genres": {g: _BASIC + ["気配", "総合判定", "債券"] for g in ("forex", "futures", "index", "bond", "coin")}},
    "p5": {"label": "全ジャンルの値段", "note": "10ジャンル全部を、値段だけ軽く",
           "genres": {g: ["値段", "気配", "経済指標", "債券", "オプション"] for g in
                      ("stock", "fund", "forex", "futures", "crypto", "coin", "index", "bond", "econ", "option")}},
}

_ENDPOINT = {"forex": "forex", "futures": "futures", "crypto": "crypto", "coin": "coin", "index": "global",
             "bond": "bonds", "econ": "economics2", "option": "options"}
_SCOPE_MARKETS = {"japan": ("japan",), "us": ("america",), "japan_us": ("japan", "america"), "world": ("global",)}
JAPAN_EXCHANGES = ("TSE", "NAG", "FSE", "SAPSE")          # 東京・名古屋・福岡・札幌
_TYPES = {"stock": ["stock", "dr"], "fund": ["fund", "structured"]}

_DATE_NAME = re.compile(r"date|_day$|time|expiration|period_end|reference-last|(^|_)exp$", re.I)
_NOT_DATE = {"all_time_high", "all_time_low", "all_time_open", "sentiment", "update_mode", "rates_time_series", "timezone"}


# ── 項目の一覧と、選んだ内容 ─────────────────────────────────────────────
@lru_cache(maxsize=1)
def catalog():
    with open(DATA, encoding="utf-8") as f:
        return json.load(f)


def _genres():
    return {g["id"]: g for g in catalog()["genres"]}


def _category(key):
    d = catalog()
    return d["cats"][d["names"][key][0]]


def clean(sel):
    """画面から来た選び方を確かめて整える。知らないジャンル・項目は落とす。形が違えば ValueError。"""
    if not isinstance(sel, dict):
        raise ValueError("tvall_select: 選んだ内容の形が違います")
    genres = _genres()
    view = sel.get("view") or "preset"
    if view not in ("preset", "genre", "custom", "all"):
        raise ValueError(f"tvall_select: 切換えの名前が不明です: {view}")
    on = sel.get("genres") if isinstance(sel.get("genres"), list) else []
    custom = sel.get("custom") if isinstance(sel.get("custom"), dict) else {}
    out = {"view": view,
           "preset": sel.get("preset") if sel.get("preset") in PRESETS else "p1",
           "genres": [g for g in genres if g in on],
           "slot": str(sel.get("slot")) if str(sel.get("slot")) in SLOTS else "1",
           "scope": sel.get("scope") if sel.get("scope") in SCOPES else "japan",
           "options": ",".join(option_symbols(sel.get("options"))),
           "symbols": "、".join(tvfind.split(sel.get("symbols"))),     # 空＝全部の銘柄
           "custom": {}}
    for slot in SLOTS:
        picked = custom.get(slot) if isinstance(custom.get(slot), dict) else {}
        kept = {}
        for g, keys in picked.items():
            if g not in genres:
                continue
            if keys == "*":
                kept[g] = "*"
            elif isinstance(keys, list):
                want = {k for k in keys if isinstance(k, str)}
                have = [k for k in genres[g]["fields"] if k in want]
                if have:
                    kept[g] = "*" if len(have) == len(genres[g]["fields"]) else have
        out["custom"][slot] = kept
    return out


def option_symbols(text):
    words = [w.strip().upper() for w in re.split(r"[,、\s]+", str(text or OPTION_DEFAULT)) if w.strip()]
    return [w for w in dict.fromkeys(words) if re.fullmatch(r"[A-Z0-9_]+:[A-Z0-9_.!&\-]+", w)][:20]


def resolve(sel):
    """選び方 → {ジャンル: [項目, …]}（一覧の順。空のジャンルは入れない）。"""
    sel = clean(sel or {})
    genres = _genres()
    if sel["view"] == "all":
        return {g: list(v["fields"]) for g, v in genres.items()}
    if sel["view"] == "genre":
        return {g: list(genres[g]["fields"]) for g in sel["genres"]}
    if sel["view"] == "custom":
        picked = sel["custom"][sel["slot"]]
        return {g: list(v["fields"]) if picked[g] == "*" else picked[g] for g, v in genres.items() if picked.get(g)}
    want = PRESETS[sel["preset"]]["genres"]
    out = {g: [k for k in genres[g]["fields"] if _category(k) in cats] for g, cats in want.items()}
    return {g: keys for g, keys in out.items() if keys}


# ── 取る ────────────────────────────────────────────────────────────
class _Stop(Exception):
    """アクセス制限か停止ボタン。ここから先は1つも取りに行かない。"""


def _post(job, market, query):
    """1回取る。403/429・停止で _Stop。つながらない・500番台は1回だけ取り直す。"""
    for again in (False, True):
        if job.stop_flag.is_set():
            raise _Stop("停止ボタンが押されました")
        try:
            obj = json.loads(tvscan.post_scan(market, query, timeout=60).decode("utf-8", errors="replace"))
            if obj.get("data") is None:
                raise RuntimeError(f"応答に data が無い（{str(obj.get('error'))[:80]}）")
            return obj
        except tvscan.ScanHTTPError as e:
            if e.status < 500 or again:
                raise
        except RuntimeError as e:
            if "停止" in str(e):                          # post_scan の 403/429
                raise _Stop(str(e)) from None
            if again:
                raise
        except (OSError, ValueError):
            if again:
                raise


def _columns(job, market, query, cols, gone):
    """{記号: [cols の値]}。その入口に無い項目があると 400 になるので、半分ずつに分けて見つけ、空にする。"""
    try:
        data = _post(job, market, {**query, "columns": cols})["data"]
        if all(len(x["d"]) == len(cols) for x in data):
            return {x["s"]: x["d"] for x in data}
        bad = "値の数が合わない"
    except tvscan.ScanHTTPError as e:
        if e.status != 400:
            raise
        bad = "HTTP 400"
    if len(cols) == 1:
        gone.append(cols[0])
        return {}
    if len(gone) >= 5:                                    # 項目ではなく頼み方が悪い。分け続けて送り続けない
        raise RuntimeError(f"取れない項目が多すぎます（{bad}）")
    half = len(cols) // 2
    a = _columns(job, market, query, cols[:half], gone)
    b = _columns(job, market, query, cols[half:], gone)
    return {s: a.get(s, [None] * half) + b.get(s, [None] * (len(cols) - half)) for s in {**a, **b}}


def _list_query(genre, opts):
    q = {"range": [0, MAX_ROWS], "sort": {"sortBy": "name", "sortOrder": "asc"}}
    if genre in _TYPES:                                   # 同じ会社は、主な上場先の1行だけ
        q["filter"] = [{"left": "type", "operation": "in_range", "right": _TYPES[genre]},
                       {"left": "is_primary", "operation": "equal", "right": True}]
    elif genre == "futures":                              # いちばん近い限月をつないだもの（1! など）
        q["filter"] = [{"left": "typespecs", "operation": "has", "right": ["continuous"]}]
    elif genre == "index":
        q["symbols"] = {"query": {"types": ["index"]}}
    elif genre == "option":
        q["index_filters"] = [{"name": "underlying_symbol", "values": option_symbols(opts)}]
    return q


def _more_japan(job, genre, have):
    """日本の一覧に出てこない銘柄の記号。have は、もう一覧にある記号。

    TradingView の一覧には、①主な上場先が海外・同じ会社の優先株など、②その日に取引が無かった銘柄
    （PRO Market の大半）が出てこない。①は条件を外して、②は手元の銘柄一覧の記号で名指しして取る（2026-12-30 に確認）。
    """
    seen = {code for mkt, code in map(tvscan._bare_code, have) if mkt in JAPAN_EXCHANGES}
    q = {**_list_query(genre, ""), "columns": ["type"]}
    q["filter"] = [q["filter"][0], {"left": "is_primary", "operation": "equal", "right": False}]
    out = []

    def take(query):
        for x in _post(job, "japan", query)["data"]:
            code = tvscan._bare_code(x["s"])[1]
            if code not in seen and x["d"][0] in _TYPES[genre]:
                seen.add(code)
                out.append(x["s"])

    try:
        take(q)
        left = [f"TSE:{c}" for c in store.all_stock_codes() if c not in seen]
        for i in range(0, len(left), ROWS):
            take({"symbols": {"tickers": left[i:i + ROWS]}, "range": [0, ROWS], "columns": ["type"]})
    except _Stop:
        raise
    except Exception as e:
        job.log("warn", f"TradingView：一覧に出てこない日本の銘柄を調べきれませんでした（{str(e)[:80]}）")
    return out


def _symbols(job, genre, sel):
    """[(入口, [記号, …]), …]"""
    if genre == "forex":                                  # 1ペアに約30の配信元がある。いちばんそろうものを1つ
        data = _post(job, "forex", {**_list_query(genre, ""), "columns": tvfx.REQUEST})["data"]
        best = (tvfx.choose(v) for v in tvfx._records(data).values())
        return [("forex", [f"{r['provider']}:{r['name']}" for r in best if r])]
    markets = _SCOPE_MARKETS[sel["scope"]] if genre in _TYPES else (_ENDPOINT[genre],)
    out = []
    for m in markets:
        data = _post(job, m, {**_list_query(genre, sel["options"]), "columns": ["name"]})["data"]
        out.append((m, list(dict.fromkeys(x["s"] for x in data))))
    if genre in _TYPES and sel["scope"] != "us":
        more = _more_japan(job, genre, [s for _, syms in out for s in syms])
        if more:
            out.append(("japan", more))
    return out


def _find(job, genre, sel, words):
    """書かれた言葉に当てはまる銘柄だけ → ([(入口, [記号, …]), …], 見つかった言葉)。形は _symbols と同じ。"""
    if genre == "option":                                 # 記号で絞る方法が TradingView に無い
        return [], set()
    cols = ["name", "description", "local_description", "base_currency_id"]
    markets = _SCOPE_MARKETS[sel["scope"]] if genre in _TYPES else (_ENDPOINT[genre],)
    rows, at = [], {}
    for m in markets:
        q = _list_query(genre, "")
        data = _post(job, m, {**q, "columns": tvfx.REQUEST if genre == "forex" else cols})["data"]
        if genre == "forex":                              # 配信元まで書いたものはそのまま、ペアだけなら1つに選ぶ
            exact = {tvfind.key(w) for w in words}
            best = {f"{r['provider']}:{r['name']}" for r in map(tvfx.choose, tvfx._records(data).values()) if r}
            data = [{"s": x["s"], "d": [x["d"][0], x["d"][1], None, None]} for x in data
                    if x["s"] in best or tvfind.key(x["s"]) in exact]
        for x in data:
            if x["s"] not in at:
                at[x["s"]] = m
                rows.append((x["s"], x["d"][0], x["d"][1:3], x["d"][3]))
    if genre in _TYPES and sel["scope"] != "us":
        names = store.stock_names()
        rows = [(s, c, [*n, names.get(c) if s.startswith("TSE:") else None], b) for s, c, n, b in rows]
        for s in _more_japan(job, genre, list(at)):
            code = tvscan._bare_code(s)[1]
            at[s] = "japan"
            rows.append((s, code, [names.get(code)], None))
    syms, hit = tvfind.match(genre, words, rows)
    out = {}
    for s in syms:
        out.setdefault(at[s], []).append(s)
    return list(out.items()), hit


def _calls(places, keys):
    return sum(-(-len(syms) // ROWS) for _, syms in places) * max(1, -(-(len(keys) + 2) // FIELDS))


def _date_text(v):
    """日付・時刻の数 → 読める文字。時刻は日本時間。日付らしくない数はそのまま。"""
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        return v
    n = int(v)
    if 19000101 <= n <= 21001231 and n == v:
        try:
            return datetime.strptime(str(n), "%Y%m%d").strftime("%Y-%m-%d")
        except ValueError:
            return v
    if 1e8 < abs(n) < 5e9:
        if n % 86400 == 0:                                # 日付だけの値は UTC の 0時
            return (datetime(1970, 1, 1) + timedelta(seconds=n)).strftime("%Y-%m-%d")
        return (datetime(1970, 1, 1) + timedelta(seconds=n, hours=9)).strftime("%Y-%m-%d %H:%M")
    return v


def is_date(key):
    return bool(_DATE_NAME.search(key)) and key not in _NOT_DATE


def _rows(job, genre, places, keys, sel, gone):
    """1行ずつ返す（LEAD の5列＋keys の値）。keys には _IN_LEAD を入れない。"""
    have = set(_genres()[genre]["fields"])
    lead = [k for k in _IN_LEAD if k in have]
    cols = lead + keys
    batches = [cols[i:i + FIELDS] for i in range(0, len(cols), FIELDS)] or [["name"]]
    dates = [is_date(k) for k in keys]
    for market, syms in places:
        for i in range(0, len(syms), ROWS):
            part = syms[i:i + ROWS]
            if genre == "option":                         # オプションは記号で絞れないので、並びの位置で取る
                q = {**_list_query(genre, sel["options"]), "range": [i, i + ROWS]}
            else:
                q = {"symbols": {"tickers": part}, "range": [0, len(part)]}
            got = []
            for b in batches:
                lost = [k for k in b if k in gone]
                ask = [k for k in b if k not in gone]
                res = _columns(job, market, q, ask, gone) if ask else {}
                if lost:
                    at = {k: n for n, k in enumerate(ask)}
                    res = {s: [d[at[k]] if k in at else None for k in b] for s, d in res.items()}
                got.append((res, len(b)))
                job.done += 1
            for s in (got[0][0] if genre == "option" else part):
                if not any(s in res for res, _ in got):
                    continue                              # 一覧のあとに無くなった銘柄
                d = [v for res, n in got for v in (res.get(s) or [None] * n)]
                head = dict(zip(lead, d))
                mkt, code = tvscan._bare_code(s)
                vals = (tvscan._cell(v) for v in d[len(lead):])
                yield [s, mkt, code, head.get("description") or "", tvscan.business_day(head.get(tvscan.DATE_COLUMN)),
                       *(_date_text(v) if is_d else v for v, is_d in zip(vals, dates))]


def _explain(plan):
    names, genres = catalog()["names"], _genres()
    return pd.DataFrame([{"ジャンル": genres[g]["label"], "分類": _category(k), "列名": names[k][1], "TradingViewの名前": k,
                          "見せ方": "日付・時刻（日本時間）に直した" if is_date(k) else ""}
                         for g, keys in plan.items() for k in keys])


def _write_zip(job, tables, notes):
    """tables（(シート名, 列名, 行を返すもの, 終わりの処理)）を、取りながら CSV にして zip へ書く。"""
    from . import exporter
    stamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    path = os.path.join(exporter.OUT_DIR, f"{exporter._prefix()}_tvall_{stamp}.zip")
    tmp = path + ".tmp"
    os.makedirs(exporter.OUT_DIR, exist_ok=True)
    try:
        with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED, compresslevel=4) as z:
            for name, columns, rows in tables:
                with z.open(f"{name}.csv", "w", force_zip64=True) as raw, \
                        io.TextIOWrapper(raw, encoding="utf-8-sig", newline="") as f:
                    w = csv.writer(f)
                    w.writerow(columns)
                    w.writerows(rows)
            for name, df in notes().items():
                z.writestr(f"{name}.csv", df.to_csv(index=False).encode("utf-8-sig"))
        os.replace(tmp, path)
    finally:
        if os.path.exists(tmp):
            os.remove(tmp)
    manifest.record(path, kind="export", source="tvall", sheet="TradingView_全ジャンル", rows=job.rows)
    return path


def fetch_tvall(job):
    opts = job.opts or {}
    sel = clean(opts.get("tvall_select") or {})
    plan = {g: [k for k in keys if k not in _IN_LEAD] for g, keys in resolve(sel).items()}
    if not plan:
        return {"TradingView": pd.DataFrame([{"エラー": "取る内容が1つも選ばれていません（TradingView の画面で選んでください）"}])}
    genres, names = _genres(), catalog()["names"]
    labels = {g: genres[g]["label"] for g in plan}
    job.log("info", f"TradingView 全ジャンル：{'・'.join(labels.values())}／項目 {sum(map(len, plan.values())):,}"
                    f"／株とファンドの国 {SCOPES[sel['scope']]}（公開値・キー不要・1.5秒間隔）")

    state = {g: {"ジャンル": labels[g], "行数": 0, "項目の数": len(k), "結果": "取りに行っていない", "備考": ""} for g, k in plan.items()}
    stopped = ""

    def fail(g, why, result="取れませんでした"):
        state[g].update({"結果": result, "備考": why})
        job.log("warn", f"TradingView {labels[g]}：{result}（{why}）")
        manifest.failed(f"TradingView_{labels[g]}", reason=why, source="TradingView",
                        url=tvscan.SCAN_URL % _ENDPOINT.get(g, _SCOPE_MARKETS[sel["scope"]][0]))

    # 1) 記号の一覧。ここで全部の大きさが分かる
    places, words, hits = {}, tvfind.split(sel["symbols"]), set()
    if words:
        job.log("info", f"取る銘柄：{sel['symbols']}（書いた銘柄だけを取ります）")
    for g in plan:
        job.current = f"{labels[g]} の一覧"
        try:
            if words:
                places[g], hit = _find(job, g, sel, words)
                hits |= hit
                if not places[g]:
                    state[g].update({"結果": "書いた銘柄は無い", "備考": "オプションは、銘柄を書いて絞ることができません" if g == "option" else ""})
                    del places[g]
                    continue
            else:
                places[g] = _symbols(job, g, sel)
            if not any(s for _, s in places[g]):
                fail(g, "1件も見つからない")
                del places[g]
        except _Stop as e:
            stopped = str(e)
            fail(g, stopped)
            break
        except Exception as e:
            fail(g, str(e)[:120])
    lost = [w for w in words if w not in hits]
    if lost and not stopped:
        job.log("warn", f"見つからない銘柄：{'、'.join(lost)}（選んだジャンル（{'・'.join(labels.values())}）の中にありません）")
    if words and not places and not stopped:
        return {"TradingView": pd.DataFrame([{"エラー": f"書いた銘柄（{sel['symbols']}）が、選んだジャンル（{'・'.join(labels.values())}）に見つかりません。"
                                                       "ジャンルか書き方を変えてください"}])}
    rows_of = {g: sum(len(s) for _, s in p) for g, p in places.items()}
    cells = sum(n * (len(LEAD) + len(plan[g])) for g, n in rows_of.items())
    job.total = max(1, sum(_calls(p, plan[g]) for g, p in places.items()))
    job.done = 0
    job.log("info", f"TradingView 全ジャンル：{sum(rows_of.values()):,}行・{cells:,}マス・通信 約{job.total:,}回")

    # 2) 値。失敗・停止は state に書き、取れた行はそのまま残す
    def stream(g):
        nonlocal stopped
        job.current = labels[g]
        gone, n = [], 0
        try:
            for row in _rows(job, g, places[g], plan[g], sel, gone):
                n += 1
                job.rows += 1
                yield row
            state[g]["結果"] = "取れた"
        except _Stop as e:
            stopped = str(e)
            fail(g, stopped, "途中まで" if n else "取れませんでした")
        except Exception as e:
            fail(g, str(e)[:120], "途中まで" if n else "取れませんでした")
        state[g]["行数"] = n
        if gone:
            state[g]["備考"] = (state[g]["備考"] + " 今は取れない項目：" + "、".join(names[k][1] for k in gone)).strip()
            job.log("warn", f"TradingView {labels[g]}：今は取れない項目 {'、'.join(gone)}（空にしました）")
        if n:
            job.log("info", f"TradingView {labels[g]}：{n:,}行")

    def tables():
        for g in places:
            if stopped:
                break
            yield f"TradingView_{labels[g]}", LEAD + [names[k][1] for k in plan[g]], stream(g)

    def notes():
        rows = [*state.values(), *({"ジャンル": f"銘柄「{w}」", "行数": 0, "項目の数": 0, "結果": "見つからない",
                                    "備考": "選んだジャンルの中にありません"} for w in lost)]
        return {"まとめ": pd.DataFrame(rows), "項目の説明": _explain(plan)}

    big = cells > XLSX_CELLS
    if big:
        job.log("info", f"{XLSX_CELLS:,}マスを超えるので、ジャンルごとの CSV を zip にまとめます")
        path = _write_zip(job, tables(), notes)
        sheets = {}
    else:
        sheets = {name: pd.DataFrame(list(rows), columns=cols) for name, cols, rows in tables()}
        sheets = {k: v for k, v in sheets.items() if len(v)}
    if not job.rows:
        if big:
            os.remove(path)
        return {"TradingView": pd.DataFrame([{"エラー": stopped or "1件も取れませんでした。ログを見てください"}])}
    if big:
        job.file = path
    out = {**notes(), **sheets}
    for df in out.values():
        df.attrs["no_tidy"] = True                        # 列名は一覧で決めたもの。整えた写しは要らない
    for g in state:
        if state[g]["結果"] == "取りに行っていない":
            manifest.skipped(f"TradingView_{labels[g]}", reason=stopped, source="TradingView")
    job.log("success", f"TradingView 全ジャンル：{job.rows:,}行を取得")
    return out


def for_ui():
    """画面に渡すもの一式。"""
    d = catalog()
    return {**d, "presets": [{"id": k, "label": v["label"], "note": v["note"],
                              "fields": resolve({"view": "preset", "preset": k})} for k, v in PRESETS.items()],
            "scopes": SCOPES, "slots": SLOTS, "xlsx_cells": XLSX_CELLS, "rows_per_call": ROWS, "fields_per_call": FIELDS,
            "seconds_per_call": SECONDS_PER_CALL, "option_default": OPTION_DEFAULT,
            "aliases": tvfind.homes()}
