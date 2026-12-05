# -*- coding: utf-8 -*-
"""nikkei225jp.com の日本・米国市場データの取得・解析・保存（第三者サイト＝独立ソース）。

この取り込みは引継ぎ仕様書「抽出ロイド君 壱号 作」(2026-11-11 v1.0) の事実部分だけを実装する。
守る方針（プロジェクトの5理念）：
  1 直列・開始間隔1.5秒以上（bulk._throttle を共用）。429/403/401 で全停止。
  2 公式配布物優先。このサイトは「独立ソース」。既存の JPX/Yahoo/日証金 テーブルには一切書かない。
  3 原本をまず保存してから、検証済みレコードを即コミット。
  4 取得元・基準日・内容ハッシュで既取得判定（同一内容は再保存しない）。
  5 ローカル完結。原本JSを eval しない（文字列を静的に括弧深度走査で切り出して JSON.parse 相当で読む）。

意味が未確定の列は名前を付けず、payload(JSON) に生のまま持つ（仕様書 G3/H の指示）。
数値の意味・正式名称・URLが将来も200かは、このモジュールでは確定しない（別途サイトで要確認）。
"""

import json
import re

# ── ソース登録（当初ok15本のうち2026-11-17にUS系4本＋data_updが404→verify降格。現状ok10本）──────────
#   url_status: ok=実添付でHTTP200かつURL確定 / verify=現在404、またはURL末尾・ホスト要再確認（既定オフ）
#   enabled   : ライブ取得(fetch_live)の既定対象。verify のものは既定で取りに行かない。
#   parser    : 下の _PARSERS のキー。
SOURCES = {
    # 日本・追加7本（実添付HTTP200）
    "NK225_index_per_up": dict(region="jp", url="https://nikkei225jp.com/_data/_nfsDATA/data/NK225_index_per_up.js",
                               parser="idx_string", var="PERup", sep="_", url_status="ok", enabled=True,
                               note="市場横断の上昇率ランキング（日経225寄与度ではない）"),
    "NK225_index_per_dw": dict(region="jp", url="https://nikkei225jp.com/_data/_nfsDATA/data/NK225_index_per_dw.js",
                               parser="idx_string", var="PERdw", sep="_", url_status="ok", enabled=True,
                               note="市場横断の下落率ランキング"),
    "dailyweek2": dict(region="jp", url="https://nikkei225jp.com/_data/_nfsDATA/data_DAY/dailyweek2.json",
                       parser="var_array", var="DAILY", url_status="ok", enabled=True,
                       note="2009-からの日経水準＋未確定24列。OHLCではない。列は c00..c23 で保持"),
    "event_imp": dict(region="jp", url="https://nikkei225jp.com/_data/_nfsDATA/data/event_imp.js",
                      parser="idx_string", var="EVE", sep="_", url_status="ok", enabled=True,
                      note="決算等イベント。年なし日付"),
    "country_jp_nk225N": dict(region="jp", url="https://nikkei225jp.com/_data/_nfsDATA/data/country_jp_nk225N.js",
                              parser="idx_string", var="N2", sep="__", url_status="ok", enabled=True,
                              fields=["code", "class_code", "name_ja", "price", "adj_price", "weight_pct",
                                      "change_pct", "change_value", "contribution", "name_en"],
                              note="日経225構成225銘柄。9番目=寄与度(円)"),
    "ajax_NDY_min": dict(region="jp", url="https://nikkei225jp.com/_data/_nfsDATA/ajaxindex/ajax_NDY_min.js",
                         parser="ndy", url_status="ok", enabled=True, note="NDY 111/211/511 のV(値)・Z(変化額)"),
    "data_upd": dict(region="jp", url="https://nikkei225jp.com/_data/_nfsDATA/data/data_upd.json",
                     parser="var_object", var="DATA_UPD", url_status="verify", enabled=False,
                     note="15カテゴリの基準日(asof)と更新日時(at)。本体値は含まない。"
                          "2026-11-17 HTTP404で取得不可。parserがvar_objectのため拡張子.js(data_upd.js)の可能性→サイトで要確認"),
    # 米国8本（実添付HTTP200）
    "country_ny": dict(region="us", url="https://nikkei225jp.com/_data/_nfsDATA/data/country_ny.js",
                       parser="ny_stocks", var="stockData", session="reg", url_status="ok", enabled=True,
                       note="米国株一覧。F集合コードで複数行。stockDataDivisor 併記"),
    "country_ny_pre": dict(region="us", url="https://nikkei225jp.com/_data/_nfsDATA/data/country_ny_pre.js",
                           parser="ny_stocks", var="stockData_pre", session="pre", url_status="ok", enabled=True),
    "country_ny_after": dict(region="us", url="https://nikkei225jp.com/_data/_nfsDATA/data/country_ny_after.js",
                             parser="ny_stocks", var="stockData_after", session="after", url_status="ok", enabled=True),
    "country_ny_gyo": dict(region="us", url="https://nikkei225jp.com/_data/_nfsDATA/data/country_ny_gyo.js",
                           parser="gyo", url_status="verify", enabled=False,
                           fields=["code", "value", "change", "change_pct", "date_text"],
                           note="米国業種指数 GYO1/GYO2。2026-11-17 HTTP404で取得不可→サイトで要確認"),
    "country_ny_ranking": dict(region="us", url="https://nikkei225jp.com/_data/_nfsDATA/data/country_ny_ranking.js",
                               parser="ranking", url_status="verify", enabled=False, note="上昇/下落/bi 各20。2026-11-17 HTTP404で取得不可→サイトで要確認"),
    "ajax_us_stock_quotes": dict(region="us", url="https://nikkei225jp.com/_data/_nfsDATA/json_us/ajax_us_stock_quotes.json",
                                 parser="us_quotes", url_status="verify", enabled=False, note="米国個別株速報633＋11業種。2026-11-17 HTTP404で取得不可→サイトで要確認"),
    # 値だけを配る差分形式。銘柄名は init 側にしか無く、now 側は並び順のハッシュ(k)だけを持つ。
    # 片方だけでは銘柄と値を結び付けられないので、取り違えるくらいならパースを失敗させる（理念3）。
    # URLは quotes と同じディレクトリに置かれている想定だが未確認のため enabled=False のまま。
    # ブラウザで取得した点検バンドルからは URL 照合で取り込める。
    "ajax_us_stock_init": dict(region="us", url="https://nikkei225jp.com/_data/_nfsDATA/json_us/ajax_us_stock_init.json",
                               parser="us_stock_init", url_status="verify", enabled=False,
                               note="米国株の初期データ。銘柄一覧（items）を配る。now の並び順の素になる"),
    "ajax_us_stock_now": dict(region="us", url="https://nikkei225jp.com/_data/_nfsDATA/json_us/ajax_us_stock_now.json",
                              parser="us_stock_now", url_status="verify", enabled=False,
                              note="米国株の現在値。v=値の配列、k=銘柄並び順のハッシュ。init が無いと解釈できない"),
    "_us_stock_master": dict(region="us", url="https://nikkei225jp.com/_data/_nfsDATA/json_us_DAY/_us_stock_master.json",
                             parser="us_master", url_status="ok", enabled=True, note="米国個別株マスター633"),
    "_us_stock_min_hm": dict(region="us", url="https://nikkei225jp.com/_data/_nfsDATA/json_us/_us_stock_min_hm.json",
                             parser="us_intraday", url_status="verify", enabled=False, note="122銘柄・f=1差分圧縮の短期系列。2026-11-17 HTTP404で取得不可→サイトで要確認"),
    # 当初8本（Console実行で200だがURL末尾・ホスト要再確認＝既定では取りに行かない）
    "R111": dict(region="jp", url="https://nikkei225jp.com/_data/_nfsDATA/json_DAY/R111.json",
                 parser="var_array", var="R111", url_status="verify", enabled=False,
                 fields=["ts_ms", "open", "high", "low", "close", "extra"], note="日経225日足OHLC（6列）"),
    "S511": dict(region="jp", url="https://nikkei225jp.com/_data/_nfsDATA/json_DAY/S511.json",
                 parser="var_array", var="S511", url_status="verify", enabled=False, note="日次価格1値（ドル円の可能性）"),
    "C111min": dict(region="jp", url="https://nikkei225jp.com/_data/_nfsDATA/json_DAY/C111min.json",
                    parser="var_array", var="C111min", url_status="verify", enabled=False, note="長期の間引き系列（分足ではない）"),
    "111_24": dict(region="jp", url="https://nikkei225jp.com/_data/_nfsDATA/json/111_24.json",
                   parser="var_array", var=None, url_status="verify", enabled=False, note="日中1分観測価格"),
    "111_24min": dict(region="jp", url="https://nikkei225jp.com/_data/_nfsDATA/json/111_24min.json",
                      parser="var_array", var=None, url_status="verify", enabled=False, note="日中2分観測価格"),
    "ajax_nikkei": dict(region="jp", url="https://jss2.nikkei225jp.com/ajaxindex/ajax_nikkei.js",
                        parser="nikkei_quote", url_status="verify", enabled=False,
                        fields=["value", "change", "change_pct", "source_time", "flag", "high", "low"],
                        note="指数速報37コード。A[code]=\"v_chg_pct_time_flag_hi_lo\""),
}


# ── eval しない静的抽出：括弧深度走査で最初の配列/オブジェクトを切り出す ─────────────
def _slice(text, start, op):
    """text[start] 付近の op('[' か '{') から対応する閉じ括弧までを、文字列・エスケープを考慮して返す。"""
    i = text.find(op, start)
    if i < 0:
        return None
    close = "]" if op == "[" else "}"
    depth = 0
    instr = False
    esc = False
    q = ""
    begin = i
    while i < len(text):
        c = text[i]
        if instr:
            if esc:
                esc = False
            elif c == "\\":
                esc = True
            elif c == q:
                instr = False
        else:
            if c in "\"'":
                instr = True
                q = c
            elif c == op:
                depth += 1
            elif c == close:
                depth -= 1
                if depth == 0:
                    return text[begin:i + 1]
        i += 1
    return None


def _json_after(text, marker, op):
    s = _slice(text, text.find(marker) if marker else 0, op)
    if s is None:
        raise ValueError(f"{marker or op} の括弧を切り出せません")
    return json.loads(s)


def _indexed(text, var):
    """IDENTIFIER[int]="escaped" 形式を順序つきで返す [(index, 文字列), ...]。重複indexは最後を採用。"""
    out = {}
    for m in re.finditer(re.escape(var) + r"\[(\d+)\]\s*=\s*(\"(?:[^\"\\]|\\.)*\"|'(?:[^'\\]|\\.)*')", text):
        out[int(m.group(1))] = _unquote(m.group(2))
    return [out[k] for k in sorted(out)]


def _unquote(lit):
    """JSの文字列リテラル（" か ' 囲み）を値にする。"""
    body = lit[1:-1]
    if lit[0] == "'":
        body = body.replace('\\"', '"').replace("\\'", "'")
        return json.loads('"' + body.replace('"', '\\"') + '"')
    return json.loads(lit)


# ── f=1 差分圧縮の復元（E8/I2）──────────────────────────────────────────────
def decode_series(series):
    """{"t":base_ms,"d":[dmin,price,...]} を [[ts_ms, price], ...] に復元。旧形式 list はそのまま。

    "c"（小数桁数）が付いている新しい形式では、値の持ち方が変わる：
      ・2つ目以降は前の値からの差分
      ・値は 10^c 倍の整数（c=2 なら 1234 は 12.34）
    "c" が無い旧形式は値をそのまま使う。両者を取り違えると、
    株価が桁違いになったり差分が絶対値として入ったりするので必ず見分ける。"""
    if series is None:
        return []
    if isinstance(series, list):
        return series
    if not isinstance(series, dict) or "t" not in series:
        return []
    pairs = series.get("d") or []
    if len(pairs) % 2:
        raise ValueError("f=1圧縮の要素数が奇数です")
    digits = series.get("c")
    delta_form = digits is not None
    scale = 10 ** int(digits) if delta_form else 1
    t = int(series["t"])
    out, running = [], None
    for i in range(0, len(pairs), 2):
        t += int(pairs[i]) * 60_000
        value = pairs[i + 1]
        if not delta_form:
            out.append([t, value])
            continue
        running = int(value) if running is None else running + int(value)
        out.append([t, round(running / scale, int(digits))])
    return out


# ── 各形式のパーサ：raw(str) → (dataset, records[list[dict]], meta[dict]) ─────────────
def _p_idx_string(raw, cfg):
    rows = _indexed(raw, cfg["var"])
    recs = []
    fields = cfg.get("fields")
    for i, s in enumerate(rows):
        parts = s.split(cfg["sep"])
        d = {"idx": i, "raw": s}
        if fields:
            for k, v in zip(fields, parts):
                d[k] = v
        else:
            d["parts"] = parts
        recs.append(d)
    return recs, {"count": len(recs)}


def _p_var_array(raw, cfg):
    var = cfg.get("var")
    arr = _json_after(raw, var if var else "", "[")
    recs = []
    fields = cfg.get("fields")
    for i, row in enumerate(arr):
        d = {"idx": i}
        if isinstance(row, list):
            if fields:
                for k, v in zip(fields, row):
                    d[k] = v
            else:                                   # 列名未確定 → c00..cNN で持つ（仕様書の指示）
                for j, v in enumerate(row):
                    d[f"c{j:02d}"] = v
            d["ts_ms"] = row[0] if row and isinstance(row[0], (int, float)) else d.get("ts_ms")
        else:
            d["value"] = row
        recs.append(d)
    return recs, {"count": len(recs), "cols": (len(arr[0]) if arr and isinstance(arr[0], list) else None)}


def _p_var_object(raw, cfg):
    obj = _json_after(raw, cfg["var"], "{")
    recs = [{"key": k, **(v if isinstance(v, dict) else {"value": v})} for k, v in obj.items()]
    return recs, {"count": len(recs), "keys": sorted(obj)}


def _p_ndy(raw, cfg):
    vals = {}
    for m in re.finditer(r"NDY(\d+)([VZ])\s*=\s*([+\-]?\d+(?:\.\d+)?)", raw):
        vals.setdefault(m.group(1), {})[m.group(2)] = float(m.group(3))
    recs = [{"code": c, "value": v.get("V"), "change": v.get("Z")} for c, v in sorted(vals.items())]
    return recs, {"count": len(recs), "codes": sorted(vals)}


def _p_nikkei_quote(raw, cfg):
    recs = []
    fields = cfg.get("fields")
    for m in re.finditer(r"\[\s*(\d+)\s*\]\s*=\s*(\"(?:[^\"\\]|\\.)*\"|'(?:[^'\\]|\\.)*')", raw):
        parts = _unquote(m.group(2)).split("_")
        d = {"code": m.group(1)}
        for k, v in zip(fields or [], parts):
            d[k] = v
        d["raw"] = _unquote(m.group(2))
        recs.append(d)
    return recs, {"count": len(recs)}


def _p_ny_stocks(raw, cfg):
    arr = _json_after(raw, f"{cfg['var']}=", "[")
    recs = [{"idx": i, "session": cfg.get("session"), **row} for i, row in enumerate(arr)]
    meta = {"count": len(recs), "unique": len({r.get("S") for r in recs})}
    for key in ("stockDataTime", "stockDataTime_pre", "stockDataTime_after", "stockDataMarket", "stockDataDivisor"):
        m = re.search(re.escape(key) + r"\s*=\s*(\"[^\"]*\"|'[^']*'|[\d.]+)", raw)
        if m:
            tok = m.group(1)
            meta[key] = _unquote(tok) if tok[0] in "\"'" else float(tok)
    return recs, meta


def _p_gyo(raw, cfg):
    recs = []
    fields = cfg["fields"]
    for var in ("GYO1", "GYO2"):
        for i, s in enumerate(_indexed(raw, var)):
            d = {"group": var, "idx": i}
            for k, v in zip(fields, s.split("_")):
                d[k] = v
            recs.append(d)
    return recs, {"count": len(recs)}


def _p_ranking(raw, cfg):
    recs = []
    for var, kind in (("RANK_up", "up"), ("RANK_dw", "down"), ("RANK_bi", "bi")):
        for i, s in enumerate(_indexed(raw, var)):
            recs.append({"ranking": kind, "idx": i, "parts": s.split("_"), "raw": s})
    return recs, {"count": len(recs)}


def _p_us_quotes(raw, cfg):
    obj = json.loads(raw)
    items = obj.get("items", {})
    recs = [{"ticker": t, **(q if isinstance(q, dict) else {"value": q})} for t, q in items.items()]
    sectors = obj.get("sectors", {})
    meta = {"count": len(recs), "sector_count": len(sectors.get("items", sectors)), "n": sectors.get("n"),
            "market": obj.get("market"), "updated": obj.get("updated"), "sectors": sectors}
    return recs, meta


def _p_us_master(raw, cfg):
    obj = json.loads(raw)
    items = obj.get("items", {})
    recs = [{"ticker": t, **(m if isinstance(m, dict) else {"value": m})} for t, m in items.items()]
    return recs, {"count": len(recs), "updated": obj.get("updated")}


def _p_us_intraday(raw, cfg):
    obj = json.loads(raw)
    items = obj.get("items", {})
    recs = []
    for t, series in items.items():
        d = {"ticker": t}
        for key in ("d1", "p1", "pa"):
            if key in series:
                d[key + "_points"] = len(decode_series(series[key]))
        if "e1" in series and isinstance(series["e1"], dict):
            for k in ("p", "a"):
                if k in series["e1"]:
                    d["e1" + k + "_points"] = len(decode_series(series["e1"][k]))
        d["series"] = series                         # 生の圧縮データも保持（復元は読み出し時）
        recs.append(d)
    return recs, {"count": len(recs), "days": obj.get("days"), "day": obj.get("day"), "f": obj.get("f"),
                  "updated": obj.get("updated")}


# ── 米国株の差分形式（init が銘柄名、now が値）──────────────────────────────
def _ticker_hash(tickers):
    """銘柄の並び順をあらわす短いハッシュ。now 側の k と突き合わせて、
    並びが変わった古い値を取り違えて入れないようにする。"""
    import hashlib
    joined = "|".join(str(t) for t in tickers)
    return hashlib.sha256(joined.encode("utf-8")).hexdigest()[:16]


def _unwrap_body(body, keys, depth=4):
    """本体が {"data": {...}} のように包まれて届くことがあるので中身を取り出す。
    探している keys のどれかが見つかった階層で止める。"""
    for _ in range(depth):
        if not isinstance(body, dict) or any(k in body for k in keys):
            return body
        inner = next((body[k] for k in ("data", "payload", "result", "response")
                      if isinstance(body.get(k), dict)), None)
        if inner is None:
            return body
        body = inner
    return body


def _us_tickers_from_init(body):
    """init の本体から銘柄コードを取り出す。並びは常に昇順にそろえる
    （JSONのキー順は送られ方で変わるため、順番の拠り所にしない）。"""
    node = body.get("q") if isinstance(body.get("q"), dict) else body
    items = node.get("items") if isinstance(node, dict) else None
    if not isinstance(items, dict):
        return []
    return sorted(str(k) for k in items)


def _p_us_stock_init(raw, cfg, context=None):
    body = json.loads(raw) if isinstance(raw, str) else raw
    body = _unwrap_body(body, ("q", "items"))
    tickers = _us_tickers_from_init(body)
    if not tickers:
        raise ValueError("初期データに銘柄一覧（items）がありません")
    if context is not None:
        context["us_tickers"] = tickers
    node = body.get("q") if isinstance(body.get("q"), dict) else body
    market = node.get("market") if isinstance(node, dict) else None
    records = [{"code": t, "idx": i, "market": market} for i, t in enumerate(tickers)]
    return records, {"tickers": len(tickers), "market": market,
                     "ticker_hash": _ticker_hash(tickers)}


def _p_us_stock_now(raw, cfg, context=None):
    body = json.loads(raw) if isinstance(raw, str) else raw
    body = _unwrap_body(body, ("v", "k", "n"))
    values = body.get("v")
    if not isinstance(values, list):
        raise ValueError("現在値の配列（v）がありません")
    tickers = (context or {}).get("us_tickers")
    if not tickers:
        raise ValueError("銘柄一覧が無いため値と銘柄を結び付けられません"
                         "（ajax_us_stock_init を一緒に取り込んでください）")
    expected = _ticker_hash(tickers)
    given = body.get("k")
    if given and given != expected:
        raise ValueError(f"銘柄の並び順が初期データと一致しません（k={given} 期待={expected}）")
    count = body.get("n")
    if count is not None and int(count) != len(values):
        raise ValueError(f"件数(n={count})と値の数({len(values)})が合いません")
    if len(values) != len(tickers):
        raise ValueError(f"値の数({len(values)})と銘柄数({len(tickers)})が合いません")
    market = body.get("m")
    records = [{"code": t, "idx": i, "price": values[i], "market": market}
               for i, t in enumerate(tickers)]
    return records, {"rows": len(records), "market": market, "ticker_hash": expected}


_PARSERS = {
    "idx_string": _p_idx_string, "var_array": _p_var_array, "var_object": _p_var_object,
    "ndy": _p_ndy, "nikkei_quote": _p_nikkei_quote, "ny_stocks": _p_ny_stocks, "gyo": _p_gyo,
    "ranking": _p_ranking, "us_quotes": _p_us_quotes, "us_master": _p_us_master, "us_intraday": _p_us_intraday,
    "us_stock_init": _p_us_stock_init, "us_stock_now": _p_us_stock_now,
}

# 他の取り込みの内容を必要とするパーサ（init の銘柄一覧を now が使う）
_CONTEXT_PARSERS = {"us_stock_init", "us_stock_now"}


def parse(name, raw, context=None):
    """ソース名と原本テキストから (records, meta) を返す。eval しない。
    context は、他の取り込みから得た手掛かり（米国株の銘柄一覧など）を渡す入れ物。"""
    cfg = SOURCES.get(name)
    if not cfg:
        raise ValueError(f"未知のソース: {name}")
    kind = cfg["parser"]
    if kind in _CONTEXT_PARSERS:
        return _PARSERS[kind](raw, cfg, context)
    return _PARSERS[kind](raw, cfg)


# ── 取り込み（ネットに出る fetch_live と、保存済み原本の ingest）────────────────────
def _hash(s):
    import hashlib
    return hashlib.sha256(s.encode("utf-8", "replace")).hexdigest()


def ingest_raw(name, raw, url=None, http_status=200, content_type=None, store=None, context=None):
    """原本テキストを保存→パース→新テーブルへ即コミット。既存の内容と同じハッシュなら再保存しない。
    戻り値: {"name","rows","skipped","fetch_id","meta"}"""
    if store is None:
        from . import store as store
    cfg = SOURCES[name]
    sha = _hash(raw)
    if store.market_seen(name, sha):
        return {"name": name, "rows": 0, "skipped": True, "reason": "同一内容（ハッシュ一致）", "sha": sha}
    try:
        records, meta = parse(name, raw, context)
        parse_status = "ok"
        err = None
    except Exception as e:
        records, meta, parse_status, err = [], {}, "error", f"{type(e).__name__}: {e}"
    byte_len = len(raw.encode("utf-8", "replace"))
    # まず取得ログ（暫定）→ 原本を保存（理念3：パース/保存が後で失敗しても原本は残る）
    fetch_id = store.market_log_fetch(name, cfg["region"], url or cfg.get("url"), http_status,
                                      content_type, sha, byte_len, parse_status, len(records), err)
    store.market_save_raw(fetch_id, name, raw)
    # レコード投入（executemany＝1トランザクションで全件 or 0件）。失敗したら取得ログを実態に合わせて直す
    if records:
        try:
            store.market_insert_records(fetch_id, name, cfg["region"], cfg.get("session"), records)
        except Exception as e:
            store.market_update_fetch(fetch_id, "store_error", 0, f"{type(e).__name__}: {e}")
            return {"name": name, "rows": 0, "skipped": False, "fetch_id": fetch_id,
                    "meta": meta, "parse_status": "store_error", "error": f"{type(e).__name__}: {e}"}
    return {"name": name, "rows": len(records), "skipped": False, "fetch_id": fetch_id,
            "meta": meta, "parse_status": parse_status, "error": err}


# 点検JSONが使う別名（us.json は論理名、jp.json はファイル名）→ SOURCES キー
_ALIAS = {
    "NY_STOCKS": "country_ny", "NY_PRE": "country_ny_pre", "NY_AFTER": "country_ny_after",
    "NY_SECTORS": "country_ny_gyo", "NY_RANKING": "country_ny_ranking",
    "US_QUOTES": "ajax_us_stock_quotes", "US_MASTER": "_us_stock_master", "US_INTRADAY": "_us_stock_min_hm",
}
_BY_URL = {cfg["url"]: name for name, cfg in SOURCES.items() if cfg.get("url")}


def resolve_source(entry):
    """点検JSONの1件（name/url を持つ dict）から SOURCES キーを特定する。URL優先。"""
    url = (entry.get("url") or "").split("?")[0]
    if url in _BY_URL:
        return _BY_URL[url]
    base = url.rsplit("/", 1)[-1]
    for name, cfg in SOURCES.items():
        if cfg.get("url", "").split("?")[0].rsplit("/", 1)[-1] == base and base:
            return name
    name = entry.get("name") or ""
    if name in _ALIAS:
        return _ALIAS[name]
    stem = re.sub(r"\.(js|json)$", "", name)
    return stem if stem in SOURCES else None


def _bundle_entries(obj):
    """点検バンドルの1件を {name, raw, url, http_status, content_type} にそろえる。
    Console出力（results に raw 文字列）と、ブラウザ保存（apiResponses に body の
    オブジェクト）の両方の形で届くため、ここで形をそろえる。"""
    out = []
    for r in obj.get("results") or []:
        out.append({"entry": r, "raw": r.get("raw"), "url": r.get("url"),
                    "http_status": r.get("httpStatus", 200), "content_type": r.get("contentType")})
    for r in obj.get("apiResponses") or []:
        if not isinstance(r, dict):                # null などが混ざっていても落とさない
            out.append({"entry": {}, "raw": None, "url": None,
                        "http_status": None, "content_type": None})
            continue
        body = r.get("body") if "body" in r else r.get("raw")
        if body is not None and not isinstance(body, str):
            # 並びで内容ハッシュが変わらないようキーを固定して文字列化する
            body = json.dumps(body, ensure_ascii=False, sort_keys=True)
        out.append({"entry": r, "raw": body, "url": r.get("url"),
                    "http_status": r.get("status", r.get("httpStatus", 200)),
                    "content_type": r.get("contentType")})
    return out


def ingest_inspection_bundle(obj, store=None, inspect=None):
    """点検JSONを丸ごと取り込む。
    Console出力（{"results":[{"name","raw","url","httpStatus",...}]}）と、
    ブラウザ保存（{"apiResponses":[{"url","status","contentType","body"}]}）の両方に対応。

    米国株の現在値のように、別の取り込み（銘柄一覧）が無いと解釈できないものがあるため、
    先に手掛かりになるものを読んでから、渡された順に取り込む。

    inspect を渡すと保存せずにその関数へ委ねる（検品ページの下見用）。"""
    entries = _bundle_entries(obj)
    resolved = [(item, resolve_source(item["entry"] if item["url"] is None
                                      else {**item["entry"], "url": item["url"]}))
                for item in entries]
    # 1周目：他の解釈に必要な手掛かり（銘柄一覧など）だけ先に集める。ここでは保存しない。
    context = {}
    for item, name in resolved:
        cfg = SOURCES.get(name) if name else None
        if not cfg or cfg.get("parser") != "us_stock_init" or item["raw"] is None:
            continue
        try:
            parse(name, item["raw"], context)
        except Exception:
            pass                                   # 手掛かりが読めなくても本番の取り込みで記録する
    # 2周目：渡された順に取り込む
    out = []
    for item, name in resolved:
        if name is None:
            out.append({"name": item["entry"].get("name"), "rows": 0, "skipped": True,
                        "reason": "登録されていないURLなので対象外"})
            continue
        if inspect is not None:                    # 下見：保存せず、何が起きるかだけ返す
            out.append(inspect(name, item["raw"], url=item["url"], http_status=item["http_status"],
                               content_type=item["content_type"], store=store, context=context))
            continue
        if item["raw"] is None:
            out.append({"name": name, "rows": 0, "skipped": True, "reason": "生データがありません"})
            continue
        out.append(ingest_raw(name, item["raw"], url=item["url"], http_status=item["http_status"],
                              content_type=item["content_type"], store=store, context=context))
    return out


def fetch_live(names=None, logger=None, store=None):
    """確定URL(enabled)のソースを直列・1.5秒ゲートで取得して取り込む。403/429で全停止。
    names 未指定なら enabled=True のソース全部。ネットに出る唯一の経路。"""
    from .bulk import fetch_public_url
    if store is None:
        from . import store as store
    targets = names or [n for n, c in SOURCES.items() if c.get("enabled") and c.get("url_status") == "ok"]
    out = []
    for name in targets:
        cfg = SOURCES.get(name)
        if not cfg or not cfg.get("url"):
            out.append({"name": name, "error": "URL未登録"})
            continue
        url = cfg["url"]
        try:
            raw = fetch_public_url(url)               # 内部で _throttle（ホスト別1.5秒ゲート）を必ず通す。
        except Exception as e:                        # 本文(bytes)のみ。403/429/401等は例外
            msg = str(e)
            out.append({"name": name, "error": msg})
            try:
                store.record_fetch_error(None, url, name, msg, "market")   # 失敗URLを一覧に残す
            except Exception:
                pass
            if any(code in msg for code in ("403", "429", "401")):
                if logger:
                    logger("error", f"{name}: アクセス制限を検知。全取得を停止します（{msg[:80]}）")
                break                                 # 理念1：制限検知で全停止
            continue
        text = raw if isinstance(raw, str) else raw.decode("utf-8", "replace")
        try:
            res = ingest_raw(name, text, url=url, http_status=200, content_type=None, store=store)
        except Exception as e:                        # 保存失敗は記録して次へ（既コミット分は維持＝理念3）
            res = {"name": name, "rows": 0, "error": f"保存失敗: {type(e).__name__}: {e}"}
        out.append(res)
        if logger:
            logger("info", f"{name}: {res.get('rows', 0)}件"
                   + ("（同一内容で省略）" if res.get("skipped") else "")
                   + (f" ／ {res['error']}" if res.get("error") else ""))
    return out
