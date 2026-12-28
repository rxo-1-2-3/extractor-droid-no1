# -*- coding: utf-8 -*-
"""TradingView の為替（tvfx モード）。選んだ通貨ペアの今の値を、1ペア1行で取る。

取得先：scanner.tradingview.com/forex/scan（株のスクリーナー tvscan と同じ公開API・キー不要）。
1回の通信で全部のペアを取る。

株の tvscan と分けている理由：為替には証券コードが無いので、統合マスターや tv_screener に混ぜない。

配信元について：
  - 同じペアを30社ほどが配信していて、値は少しずつ違い、買値・売値や出来高が無い配信元もある。
  - 1ペアにつき、項目がいちばんそろう配信元を1つ選ぶ。同じなら PREFERRED の順。
  - どこを使ったかは「配信元」の列に出す。出来高はその配信元だけの数で、市場全体の数ではない。
"""
import json
import re
from datetime import date, datetime, timedelta, timezone

import pandas as pd

from . import bulk, manifest, tvscan

SHEET = "TradingView_為替"
MARKET = "forex"
URL = tvscan.SCAN_URL % MARKET
JST = timezone(timedelta(hours=9))
DEFAULT_PAIRS = "USDJPY,EURJPY,GBPJPY,AUDJPY,EURUSD"
PREFERRED = ("OANDA", "FX_IDC")
MAX_ROWS = 10000
STALE_DAYS = 4                       # いちばん新しい配信元よりこれ以上古いものは、更新が止まったとみなす（土日を挟んでも残る幅）

JP_NAMES = {
    "USDJPY": "ドル円", "EURJPY": "ユーロ円", "GBPJPY": "ポンド円", "AUDJPY": "豪ドル円",
    "NZDJPY": "NZドル円", "CADJPY": "カナダドル円", "CHFJPY": "スイスフラン円",
    "CNHJPY": "人民元円", "ZARJPY": "南アランド円", "TRYJPY": "トルコリラ円", "MXNJPY": "メキシコペソ円",
    "EURUSD": "ユーロドル", "GBPUSD": "ポンドドル", "AUDUSD": "豪ドルドル", "NZDUSD": "NZドルドル",
    "USDCHF": "ドルスイスフラン", "USDCAD": "ドルカナダドル", "USDCNH": "ドル人民元",
    "EURGBP": "ユーロポンド",
}
_BY_JP = {v: k for k, v in JP_NAMES.items()}

# TradingView の項目名 → 列名。出力はこの順（列を足すときは最後に足す）
FIELDS = (
    ("close", "現在値"), ("open", "始値"), ("high", "高値"), ("low", "安値"),
    ("close[1]", "前日の終値"), ("change_abs", "前日比"), ("change", "前日比(%)"),
    ("bid", "買値"), ("ask", "売値"), ("volume", "出来高"),
)
REQUEST = ["name", "description"] + [f for f, _ in FIELDS] + ["update_time", tvscan.DATE_COLUMN]
COLUMNS = ["ペア", "日本語名"] + [h for _, h in FIELDS] + ["配信元", "更新時刻(日本時間)", tvscan.DATE_HEADER, "取得時刻"]


def parse_pairs(text):
    """設定の文字列 → (ペアのリスト, 読めなかった語のリスト)。書いた順・重複なし。"""
    pairs, bad = [], []
    for word in re.split(r"[,、，\n]+", str(text or "").strip() or DEFAULT_PAIRS):
        word = word.strip()
        if not word:
            continue
        code = _BY_JP.get(word) or re.sub(r"[\s/_\-]", "", word).upper()
        if not re.fullmatch(r"[A-Z]{6}", code):
            bad.append(word)
        elif code not in pairs:
            pairs.append(code)
    return pairs, bad


def _filled(rec):
    """値が入っている項目の数。出来高の 0 は「配信していない」なので数えない。"""
    return sum(1 for f, _ in FIELDS if rec.get(f) is not None and not (f == "volume" and not rec[f]))


def _rank(rec):
    p = rec["provider"]
    return (-_filled(rec), PREFERRED.index(p) if p in PREFERRED else len(PREFERRED), p)


def choose(records):
    """同じペアの配信元の中から1つ選ぶ。現在値が無いもの・更新が止まったものは使わない。"""
    alive = [r for r in records if r.get("close") is not None]
    days = [r["day"] for r in alive if r["day"]]
    if days:
        oldest = (date.fromisoformat(max(days)) - timedelta(days=STALE_DAYS)).isoformat()
        alive = [r for r in alive if r["day"] >= oldest]
    return min(alive, key=_rank) if alive else None


def _records(data):
    """応答の data → {ペア: [配信元ごとの辞書, …]}。"""
    out = {}
    for item in data:
        provider, _ = tvscan._bare_code(item.get("s", ""))
        rec = dict(zip(REQUEST, item.get("d") or []))
        rec.update(provider=provider, day=tvscan.business_day(rec.get(tvscan.DATE_COLUMN)))
        out.setdefault(rec.get("name"), []).append(rec)
    return out


def _jst(sec):
    try:
        return datetime.fromtimestamp(float(sec), JST).strftime("%Y-%m-%d %H:%M:%S") if sec else ""
    except (TypeError, ValueError, OverflowError, OSError):
        return ""


def _row(pair, rec, at):
    row = {"ペア": pair, "日本語名": JP_NAMES.get(pair) or rec.get("description") or ""}
    row.update({head: rec.get(field) for field, head in FIELDS})
    if not row["出来高"]:
        row["出来高"] = None
    row.update({"配信元": rec["provider"], "更新時刻(日本時間)": _jst(rec.get("update_time")),
                tvscan.DATE_HEADER: rec["day"], "取得時刻": at})
    return row


def _stopped(job, reason):
    job.log("error", f"TradingView 為替：取れませんでした（{reason}）")
    manifest.failed(SHEET, reason=reason, source="TradingView", url=URL)
    return {SHEET: pd.DataFrame([{"結果": "取れませんでした", "説明": reason}])}


def fetch_tvfx(job):
    pairs, bad = parse_pairs((job.opts or {}).get("tvfx_pairs"))
    for word in bad:
        job.log("warn", f"TradingView 為替：「{word}」は通貨ペアとして読めません（例 USDJPY、USD/JPY、ドル円）")
        manifest.failed(f"為替_{word}", reason="通貨ペアとして読めない", source="TradingView", url=URL)
    if not pairs:
        return _stopped(job, "通貨ペアが1つもありません")
    job.total = len(pairs)
    job.log("info", f"TradingView 為替：{'・'.join(pairs)} を取ります（公開値・キー不要・通信は1回）")
    at = datetime.now(JST).strftime("%Y-%m-%d %H:%M:%S")
    try:
        raw = tvscan._scan(MARKET, REQUEST, MAX_ROWS, names=pairs)
    except Exception as e:
        return _stopped(job, str(e))
    try:
        by_pair = _records(json.loads(raw.decode("utf-8", errors="replace")).get("data") or [])
    except Exception as e:
        bulk._save_raw("tvfx", "為替", ".json", raw, 0, source_url=URL, job=job)
        return _stopped(job, f"応答が読めません: {e}")

    rows = []
    for i, pair in enumerate(pairs, 1):
        rec = choose(by_pair.get(pair, []))
        if rec is None:
            job.log("warn", f"TradingView 為替：{pair} が見つかりません（名前を確かめてください）")
            manifest.failed(f"為替_{pair}", reason="TradingView に無い", source="TradingView", url=URL)
        else:
            rows.append(_row(pair, rec, at))
        job.done = i
    day = max((r[tvscan.DATE_HEADER] for r in rows), default="")
    bulk._save_raw("tvfx", "為替", ".json", raw, len(rows), source_url=URL, job=job,
                   market_date=day, market_date_from="中身の相場日（time_business_day）")
    if not rows:
        return _stopped(job, "選んだ通貨ペアが1つも見つかりません")
    job.rows = len(rows)
    job.log("success", f"TradingView 為替：{len(rows)} ペア（相場日 {day or '不明'}）")
    return {SHEET: pd.DataFrame(rows, columns=COLUMNS)}
