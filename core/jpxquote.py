"""JPX株価情報（quote.jpx.co.jp）の公式JSONから株価・日足・投資指標を取得する。

取得元（実機のネットワーク記録で確認済み）:
    GET https://quote.jpx.co.jp/jpxhp/jcgi/wrap/qjsonp.aspx?F=ctl/stock_detail&qcode=<4桁>

なぜHTMLではなくJSONなのか
--------------------------
株価情報ページ(index.aspx?F=stock_detail…)のHTMLは見出しだけの空の器で、
値は stock_detail.js がこのJSONを取ってきて差し込んでいる。実機で保存した
4タブ（information/historical/investment/chart）のHTMLには、データを入れる
td が合計730個あって、数字が入っているものは1つも無かった。
HTMLを解析しても「-」が並ぶだけなので、JSONを直接取る。

1銘柄1リクエストで、現在値・日足（約360営業日）・投資指標がまとめて返る。
JPX銘柄詳細（3リクエスト／銘柄）より軽い。

理念との関係
------------
・理念1: fetch_public_url がホスト別1.5秒ゲートを守る。別ホストなので
  www2.jpx.co.jp 側の間隔とは独立に効く。
・理念3: 応答JSONはそのまま生保存する。
・理念4: 1リクエストで3種類ぶん取れるので、同じものを二度取らない。
"""

from __future__ import annotations

import json
import os
import re
from typing import Any

import pandas as pd

from . import cache, chunk, fields
from .utils import safe_sheet_name

QUOTE_JSON_URL = "https://quote.jpx.co.jp/jpxhp/jcgi/wrap/qjsonp.aspx?F=ctl/stock_detail&qcode=%s"

# 株価情報ページがもう1つ叩いているエンドポイント。返るのは {"status":0,"message":""} だけで
# 銘柄のデータは入っていない。ページ上部に出す「お知らせ」の本文で、配信停止や遅延が
# あるときにここへ文章が入る。値が空で返る理由がこれで分かることがあるため、
# 実行の最初に1回だけ見て、中身があればログに出す。銘柄ごとには叩かない。
QUOTE_ALERT_URL = ("https://quote.jpx.co.jp/jpxhp/jcgi/wrap/alertmessage.aspx"
                   "?template=stock_detail&disptype=information&quote=%s")

# コード正規化: 5桁 → 4桁（末尾チェック桁を落とす）／1301.T のような接尾辞も外す
_CODE_RE = re.compile(r"^([0-9A-Za-z]{4})[0-9]$")
# qjsonp という名前だが実機は素のJSONを返す。万一 callback(...) で包まれても読めるようにする。
_JSONP_RE = re.compile(r"^[^({]*\((.*)\)\s*;?\s*$", re.S)

# 現在値シートの項目 → JSONのキー。実機の応答で確認した対応。
_QUOTE_FIELDS = (
    ("銘柄名", "FLLN"),                 # NAME は "極　洋" のように全角空白が入るので FLLN を使う
    ("英文名", "FLLNE"),
    ("ISINコード", "ISIN"),
    ("市場区分", "LISS_CNV"),           # LISS は半角カナ(ﾌﾟﾗｲﾑ)なので変換済みの方を使う
    ("業種", "JSEC_CNV"),
    ("業種コード", "JSEC"),
    ("売買単位", "LOSH"),
    ("日付", "ZXD"),
    ("現在値", "DPP"),
    ("現在値時刻", "DPPT"),
    ("始値", "DOP"),
    ("高値", "DHP"),
    ("安値", "DLP"),
    ("前日終値", "PRP"),
    ("前日比", "DYWP"),
    ("前日比率", "DYRP"),
    ("売買高", "DV"),
    ("売買代金", "DJ"),
    ("時価総額", "MKCP"),
    ("発行済株式数", "SHRK"),
    ("売気配", "QAP"),
    ("買気配", "QBP"),
    ("年初来高値", "YHPR"),
    ("年初来高値日", "YHPD"),
    ("年初来安値", "YLPR"),
    ("年初来安値日", "YLPD"),
    ("取引所", "EXCC"),
)

# 投資指標（INDEX_INFOMATION の各要素）の項目 → キー
_INDEX_FIELDS = (
    ("決算期", "YEAR"),
    ("連単種別", "FY"),
    ("EPS", "EPS"),
    ("1株当たり純資産", "CPTLPSTK"),
    ("ROE", "ROE"),
    ("PER", "PER"),
    ("PBR", "PBR"),
    ("年間配当金", "DIVD"),
    ("発行済株式数_千株", "KABU"),
)

# 日足 A_HISTDAYL の列。1行 = カンマ区切り11列。
#   0-5 は実機の historical タブの見出し（日付/始値/高値/安値/終値/売買高）と一致。
#   7-10 は実データ35銘柄×360営業日で確認した。根拠:
#     ・列7が0の行は951行あるのに、列8が0の行は1行も無い。制度信用で売建できない
#       銘柄（非貸借銘柄）は売残0・買残あり、逆は起こらない。→ 列7が売、列8が買。
#       実際、列7が常に0なのはグロース/スタンダードの10銘柄だった。
#     ・列8 > 列7 が全2,240行の98.4%（買残の方が大きいのが通常）。
#     ・列9÷列7、列10÷列8 を平均建単価とみると終値の0.95〜1.8倍に収まる（妥当）。
#       対応を入れ替えると0.000〜19,000倍になり成り立たない。→ 9は売、10は買の金額。
#     ・株数は株単位（千株ではない）。上の単価計算が成り立つのはこの単位のとき。
#   値が入る日付:
#     ・列7/8 は毎週金曜（74週ぶん）＋ 直近47営業日は毎日
#     ・列9/10 は直近47営業日（2026/09/25〜12/03）のみ
#     ・最新営業日(12/04)には入らない。信用残高の公表が2営業日後なのと整合。
#     この境目が35銘柄とも同じ日付なので、銘柄ごとの日々公表指定ではなく
#     配信側が日次に切り替えた日と思われる（理由は未確認）。
#   列6（備考コード）は 0229/0221/0226 の3種。出るのは3月末・6月末・9月末・12月末の
#   権利付最終売買日だった。コードの意味そのものは未確認。
_HIST_COLUMNS = ("日付", "始値", "高値", "安値", "終値", "売買高", "備考コード",
                 "信用売残", "信用買残", "信用売残金額", "信用買残金額")

# 日付の表記ゆれを吸収する。JSONは "2026/12/04"、画面の input[type=date] は "2026-12-04"。
_DATE_RE = re.compile(r"(\d{4})\D?(\d{1,2})\D?(\d{1,2})")

# 日足の絞り込みの選び方。
#   all    取得できる日付のすべて（JSONが返す約360営業日ぶん）
#   range  ほしい日付（開始日〜終了日。片方だけでも効く。同じ日を入れれば単日）
#   latest 現在の最新データだけ（日足は最新1行のみ）
_RANGE_MODES = ("all", "range", "latest")
_RANGE_LABELS = {"all": "取得できる日付のすべて",
                 "range": "ほしい日付",
                 "latest": "現在の最新データだけ"}


def _canon_date(raw) -> str:
    """2026/12/04・2026-12-04・20261204 → "20261204"。日付として読めなければ空。"""
    m = _DATE_RE.match(str(raw or "").strip())
    if not m:
        return ""
    y, mo, d = m.groups()
    return f"{int(y):04d}{int(mo):02d}{int(d):02d}"


def _fmt_date(ymd: str) -> str:
    """"20261204" → "2026/12/04"（ログ表示用）。"""
    return f"{ymd[0:4]}/{ymd[4:6]}/{ymd[6:8]}" if len(ymd) == 8 else (ymd or "—")


def _resolve_range(opts: dict) -> tuple[str, str, str]:
    """日足の絞り込み設定を (モード, 開始, 終了) に正規化する。

    日付の指定が無いまま range を選ばれても落とさない。絞り込めないので all に倒す。
    開始と終了が逆でも入れ替えて通す（打ち間違いで0行になるのを避ける）。
    """
    mode = str(opts.get("jpxquote_range") or "all").strip().lower()
    if mode not in _RANGE_MODES:
        mode = "all"
    dfrom = _canon_date(opts.get("jpxquote_from") or opts.get("start_date") or "")
    dto = _canon_date(opts.get("jpxquote_to") or opts.get("end_date") or "")
    if dfrom and dto and dfrom > dto:
        dfrom, dto = dto, dfrom
    if mode == "range" and not dfrom and not dto:
        mode = "all"
    if mode != "range":
        dfrom = dto = ""
    return mode, dfrom, dto


def _range_note(mode: str, dfrom: str, dto: str) -> str:
    """絞り込み設定を1行の日本語にする。"""
    if mode == "latest":
        return "日足は最新1日だけ"
    if mode == "range":
        if dfrom and dto:
            span = f"{_fmt_date(dfrom)}〜{_fmt_date(dto)}"
        elif dfrom:
            span = f"{_fmt_date(dfrom)}以降"
        else:
            span = f"{_fmt_date(dto)}以前"
        return f"日足は {span}"
    return "日足は取得できる日付のすべて"


def _span(rows: list[dict[str, str]]) -> tuple[str, str]:
    """行の集まりから (最古, 最新) を取り出す。日付が読めない行は無視する。"""
    dates = sorted(d for d in (_canon_date(r.get("日付")) for r in rows) if d)
    return (dates[0], dates[-1]) if dates else ("", "")


def _filter_history(rows: list[dict[str, str]], mode: str,
                    dfrom: str, dto: str) -> list[dict[str, str]]:
    """日足を日付で絞る。

    絞るのは出力の行だけで、応答JSONは丸ごと生保存してある（理念3）。
    あとから別の日付がほしくなっても、取り直さずに原本から作れる。
    日付として読めない行は捨てない。黙って落とすと気づけない。
    """
    if mode == "all" or not rows:
        return rows
    if mode == "latest":
        newest = max((_canon_date(r.get("日付")) for r in rows), default="")
        if not newest:
            return rows                       # 日付が1つも読めない＝絞りようがない
        return [r for r in rows if _canon_date(r.get("日付")) == newest]
    out = []
    for row in rows:
        d = _canon_date(row.get("日付"))
        if not d:
            out.append(row)
            continue
        if dfrom and d < dfrom:
            continue
        if dto and d > dto:
            continue
        out.append(row)
    return out


def _canon_code(raw: str) -> str:
    """1301 / 1301.T / 13010 → 1301 に正規化する。"""
    raw = str(raw).strip().upper()
    if "." in raw:                      # 1301.T / 1301.JP などの市場接尾辞
        raw = raw.split(".", 1)[0].strip()
    m = _CODE_RE.match(raw)
    return m.group(1) if m else raw


def _b():
    from . import bulk
    return bulk


def _loads(raw: bytes) -> dict[str, Any]:
    """応答本文をJSONとして読む。callback(...) で包まれていても剥がす。"""
    text = raw.decode("utf-8", errors="ignore").strip()
    if not text.startswith("{"):
        m = _JSONP_RE.match(text)
        if m:
            text = m.group(1).strip()
    return json.loads(text)


def _pick_record(payload: dict[str, Any], code4: str) -> dict[str, Any] | None:
    """応答から目的の銘柄のレコードを取り出す。

    data のキーは "1301/T" のように市場付き。4桁が前方一致するものを選ぶ。
    """
    section = payload.get("section1") or {}
    data = section.get("data") or {}
    if not isinstance(data, dict) or not data:
        return None
    want = code4.upper()
    for key, rec in data.items():
        if str(key).upper().startswith(want) and isinstance(rec, dict):
            return rec
    first = next(iter(data.values()))
    return first if isinstance(first, dict) else None


def _history_rows(code4: str, blob: str) -> list[dict[str, str]]:
    """A_HISTDAYL（改行区切りのCSV文字列）を行dictにする。

    列数が想定と違っても捨てない。足りない分は空にし、余った分は
    「列12」のような名前で残す。黙って落とすと気づけない。
    """
    rows = []
    for line in str(blob or "").split("\n"):
        line = line.strip()
        if not line:
            continue
        cells = line.split(",")
        if not cells or not cells[0]:
            continue
        row = {"証券コード": code4}
        for i, name in enumerate(_HIST_COLUMNS):
            row[name] = cells[i].strip() if i < len(cells) else ""
        for i in range(len(_HIST_COLUMNS), len(cells)):
            row[f"列{i + 1}"] = cells[i].strip()
        rows.append(row)
    return rows


def price_rows(hist: list[dict[str, str]]) -> list[dict[str, Any]]:
    """日足（_history_rows の結果）を、株価DB（store.upsert_prices）に入れる形にする。"""
    from .utils import to_num
    rows = []
    for r in hist:
        ymd = _canon_date(r.get("日付"))
        if not ymd:
            continue
        rows.append({"date": f"{ymd[:4]}-{ymd[4:6]}-{ymd[6:]}",
                     "open": to_num(r.get("始値")), "high": to_num(r.get("高値")),
                     "low": to_num(r.get("安値")), "close": to_num(r.get("終値")),
                     "volume": to_num(r.get("売買高")), "adj_close": None})
    return rows


def _fill_market(row: dict[str, str], rec: dict[str, Any]) -> None:
    """市場区分が空のとき、生の LISS から埋める。

    実データのETF14本はすべて LISS_CNV が空で返り、市場区分の列が空欄になった。
    LISS は半角カナ（ﾌﾟﾗｲﾍﾞ 等）で返ることがあるので全角に直してから入れる。
    ※ETFで LISS 側に値が入っているかは未確認。両方空なら空のまま（作らない）。
    """
    if row.get("市場区分"):
        return
    import unicodedata
    raw = str(rec.get("LISS", "") or "").strip()
    if raw:
        row["市場区分"] = unicodedata.normalize("NFKC", raw).strip()


CLOSE_READY = (15, 50)       # 大引け（15:30）の値が出そろう時刻（配信は約15分遅れ＋余裕5分）


def _before_close(code4, opts, now=None) -> bool:
    """きょうの原本が、大引けの値の出る前に取ったものか（いまはもう出ているのに）。

    同じ日の原本は使い回すが、朝や場中に取った原本を大引け後に読むと、前の日や場中の値を
    「大引け後の株価」として出してしまう。そのときは使わずに取り直す。
    """
    from datetime import datetime

    from .utils import is_business_day
    now = now or datetime.now()
    ready = now.replace(hour=CLOSE_READY[0], minute=CLOSE_READY[1], second=0, microsecond=0)
    if now < ready or not is_business_day(now.date()):
        return False
    path = cache.find("JPX株価", safe_sheet_name(code4), ".json", opts=opts)
    return bool(path) and os.path.getmtime(path) < ready.timestamp()


def _fetch_one(code4: str, opts=None, counter=None) -> tuple[dict[str, Any] | None, bytes]:
    """1銘柄ぶんのJSONを取得して (レコード, 生バイト) を返す。

    理念4：同じ日に取った原本が output/raw に残っていれば、それを読んで通信しない。
    """
    if opts is not None:
        cached = None if _before_close(code4, opts) else \
            cache.load("JPX株価", safe_sheet_name(code4), ".json", opts=opts)
        if cached:
            try:
                payload = _loads(cached)
                if payload.get("status") in (0, "0", None):
                    section = payload.get("section1") or {}
                    if str(section.get("hitcount", "")) not in ("0", ""):
                        if counter is not None:
                            counter.hit(float((opts or {}).get("sleep_min", 2.0) or 2.0))
                        return _pick_record(payload, code4), cached
            except Exception:
                pass            # 読めない原本は無いものとして取りに行く
    if counter is not None:
        counter.miss()
    b = _b()
    url = QUOTE_JSON_URL % code4
    try:
        raw = b.fetch_public_url(url, headers={             # 1.5秒ゲートは内部で厳守
            "Referer": "https://quote.jpx.co.jp/jpxhp/main/index.aspx"
                       "?F=stock_detail&disptype=information&qcode=%s" % code4,
            "Accept": "application/json, text/javascript, */*",
        })
    except b._PublicHTTPError as e:
        # 5xx・404 はアクセス制限ではない。RuntimeError のままだと全体が止まるので包み直す
        from .chunk import ServerHTTPError
        raise ServerHTTPError(e.status) from e
    payload = _loads(raw)
    if payload.get("status") not in (0, "0", None):
        return None, raw
    section = payload.get("section1") or {}
    if str(section.get("hitcount", "")) in ("0", ""):
        return None, raw
    return _pick_record(payload, code4), raw


def _check_notice(job, code4: str) -> str:
    """JPXのお知らせを1回だけ見て、本文があればログに出す。返り値は本文。

    取得できなくても本体の取得は続ける。お知らせが読めないことは
    株価が取れないことではない。
    """
    b = _b()
    url = QUOTE_ALERT_URL % code4
    try:
        raw = b.fetch_public_url(url, headers={
            "Referer": "https://quote.jpx.co.jp/jpxhp/main/index.aspx"
                       "?F=stock_detail&disptype=information&qcode=%s" % code4,
            "Accept": "application/json, text/javascript, */*",
        })
        payload = _loads(raw)
    except Exception as e:
        job.log("info", f"JPX株価情報：お知らせの確認を省略しました（{e}）")
        return ""

    message = str(payload.get("message") or "").strip()
    status = payload.get("status")
    if message or status not in (0, "0", None):
        b._save_raw("JPX株価_お知らせ", safe_sheet_name(code4), ".json", raw, 0,
                    source_url=url)
    if message:
        job.log("warn", f"JPX株価情報：JPXからのお知らせ「{message}」")
    elif status not in (0, "0", None):
        job.log("warn", f"JPX株価情報：お知らせの status が {status} です")
    return message


NONE_STREAK_STOP = 20             # 「該当なし」がこれだけ続いたら、断られたとみなして止める


def _record_coverage(job, opts, target, got, none, failed):
    """対象の何銘柄が取れたかをログと取得記録に残す。全銘柄そろっていなければ「一部だけ」になる。"""
    from . import manifest
    left = target - got - none - failed
    manifest.coverage("JPX株価", target=target, got=got, none=none, failed=failed, left=max(left, 0))
    job.log("info", f"JPX株価情報：対象 {target:,} 銘柄のうち {got:,} 銘柄を取得"
                    f"（該当なし {none:,}／失敗 {failed:,}／未取得 {max(left, 0):,}）")
    if opts.get("target_warning"):                       # 対象そのものが少なすぎる（core/runner.py）
        manifest.failed("JPX株価_対象銘柄", reason=opts["target_warning"], source="jpxquote")
    if left > 0 and not job.stop_flag.is_set():
        manifest.failed("JPX株価_未取得", reason=f"途中で止まり {left:,} 銘柄が残っています", source="jpxquote")
    if none > max(20, target * 0.1):                     # 上場廃止で数銘柄は出る。1割を超えるのはおかしい
        manifest.failed("JPX株価_該当なし", source="jpxquote",
                        reason=f"該当なしが {none:,} 銘柄あります（コードの書式か配信の形が変わった可能性）")


def fetch_jpxquote(job):
    """JPX株価情報（公式JSON）から現在値・日足・投資指標を取得する。

    opts: max_tickers / sleep_min / jpxquote_range / jpxquote_from / jpxquote_to
    出力シート: JPX株価_現在値 / JPX株価_日足 / JPX株価_投資指標

    日付の絞り込みは取得後に行う。1銘柄1リクエストで日足がまとめて返る作りなので、
    日付を狭めてもリクエスト数は変わらない（JPXへの負荷は同じ）。狭まるのは出力の行数だけ。
    """
    import time

    b = _b()
    opts = getattr(job, "opts", {}) or {}
    sleep = max(float(opts.get("sleep_min", 2.0) or 2.0), b._HOST_MIN_INTERVAL)
    max_tickers = int(opts.get("max_tickers", 0) or 0)

    tickers = list(getattr(job, "tickers", None) or [])
    if not tickers:
        job.log("error", "JPX株価情報：対象の証券コードがありません")
        return {"エラー": pd.DataFrame([{"エラー": "対象の証券コードがありません"}])}

    # 4桁に正規化してから重複を落とす（理念4：同じものを二度取らない）
    uniq, seen = [], set()
    for raw in tickers:
        code = _canon_code(raw)
        if code and code not in seen:
            seen.add(code)
            uniq.append(code)
    if len(uniq) < len(tickers):
        job.log("info", f"JPX株価情報：重複を除いて {len(tickers)}件 → {len(uniq)}銘柄にまとめました")
    tickers = uniq
    if max_tickers > 0:
        tickers = tickers[:max_tickers]

    rmode, dfrom, dto = _resolve_range(opts)
    if str(opts.get("jpxquote_range") or "").strip().lower() == "range" and rmode == "all":
        job.log("warn", "JPX株価情報：ほしい日付が空欄なので、取得できる日付のすべてにしました")

    # 一括「ストップ予想 大引け後」では、当日の4本値を先に TradingView でまとめて取り、
    # ここで取るのは TradingView に無い銘柄だけにする（core/tvquote.py。使えない日は全銘柄のまま）
    from . import tvquote
    all_n = len(tickers)

    def _one(code4):
        rec, raw = _fetch_one(code4, opts=opts)
        if rec is not None:                           # 原本に残すので、下の本番では読み直すだけになる
            b._save_raw("JPX株価", safe_sheet_name(code4), ".json", raw, 1, source_url=QUOTE_JSON_URL % code4)
        return rec

    tv, tickers = tvquote.fetch(job, opts, tickers, _one, sleep)
    if tv:
        opts = {**opts, "resume_enabled": False}      # 残りは少ない。続きから始めると TradingView の行が抜ける

    # 続きから（前回が途中で終わっていれば、済みの銘柄を飛ばす）
    # ストップ予想の一括では「何日の分か」も条件に入れる。前の日に途中で終わった続きにすると、
    # 済みの銘柄だけ前の日の株価のまま「全銘柄取れた」になってしまうため。
    day = {"day": opts["want_day"]} if opts.get("want_day") else {}
    sp = chunk.Splitter("jpxquote", job, opts, tickers,
                        extra={"range": rmode, "from": dfrom, "to": dto,
                               "fields": (opts.get("fields") or {}).get("jpxquote"), **day},
                        label="JPX株価情報")
    tickers = sp.start(tickers)
    if not tickers:
        job.log("success", "JPX株価情報：前回でぜんぶ取り終わっています（取る銘柄がありません）")
        sp.finish(complete=True)
        _record_coverage(job, opts, all_n, all_n, 0, 0)
        return {"JPX株価情報": pd.DataFrame([{"結果": f"前回で{all_n}銘柄すべて取得済み"}])}

    hits = cache.Counter("JPX株価情報")

    job.total = len(tickers)
    job.done = 0
    job.log("info", f"JPX株価情報：{len(tickers)}銘柄を取得開始"
                    f"（{sleep:.1f}秒間隔・公式/標準UA/認証なし）")
    job.log("info", f"JPX株価情報：{_range_note(rmode, dfrom, dto)}"
                    f"{'' if rmode == 'all' else '（原本のJSONは全期間ぶん残します）'}")

    if chunk.chunk_rows(opts):
        job.log("info", f"JPX株価情報：溜まった行が {chunk.chunk_rows(opts):,}行に達したら"
                        f"一旦ファイルに保存して、そのまま続きを取ります")

    _check_notice(job, tickers[0])                    # 配信停止・遅延のお知らせを1回だけ確認
    time.sleep(sleep)

    # 列の名前と順番は JPX だけのときと同じ。TradingView に無い項目は空、取得元だけ右端に足す
    names = ["証券コード"] + [n for n, _k in _QUOTE_FIELDS] + [tvquote.SOURCE_COL]
    quotes: list[dict[str, str]] = [{n: r.get(n, "") for n in names} for r in tv.values()]
    hist: list[dict[str, str]] = []
    index_rows: list[dict[str, str]] = []
    seen_keys: dict = {}              # 応答に入っていた項目（次に選べるようにするため）
    SH_Q = safe_sheet_name("JPX株価_現在値")
    SH_H = safe_sheet_name("JPX株価_日足")
    SH_I = safe_sheet_name("JPX株価_投資指標")
    sp.add({SH_Q: quotes, SH_H: hist, SH_I: index_rows})
    miss = fail = taken = 0
    avail_from = avail_to = ""      # 取得できた日付の全体の幅（絞り込み前）
    dropped = 0                     # 絞り込みで出力から外した行数
    empty_codes: list[str] = []     # 指定日に1行も無かった銘柄
    failed: dict[str, Exception] = {}   # 取れなかった銘柄 → 最後のエラー（取り直しのあとで記録する）
    halted = False                      # アクセス制限・連続失敗で止めた（取り直さない）
    none_run: list[str] = []            # いま続いている「該当なし」の銘柄（続きすぎたら断りとみなす）

    def _take(code4, rec, raw):
        """取れた1銘柄ぶんを表に足す（本番の1周目と、最後の取り直しで同じ処理）。"""
        nonlocal avail_from, avail_to, dropped, taken
        taken += 1
        b._save_raw("JPX株価", safe_sheet_name(code4), ".json", raw, 1,
                    source_url=QUOTE_JSON_URL % code4)
        row = {"証券コード": code4}
        for name, key in _QUOTE_FIELDS:
            row[name] = str(rec.get(key, "") or "")
        _fill_market(row, rec)
        if tv:
            row[tvquote.SOURCE_COL] = "JPX"
        quotes.append(row)
        if len(seen_keys) < 400:        # 応答のキーを拾う（上限つき）
            fields.collect_keys(seen_keys, rec,
                                mapped_keys=[k for _, k in _QUOTE_FIELDS])

        all_rows = _history_rows(code4, rec.get("A_HISTDAYL", ""))
        lo, hi = _span(all_rows)
        if lo and (not avail_from or lo < avail_from):
            avail_from = lo
        if hi and (not avail_to or hi > avail_to):
            avail_to = hi
        if opts.get("jpxquote_save_prices") and all_rows:   # 横結合マスターが読む株価DBへ（JPX印）
            from . import store
            store.upsert_prices(code4, price_rows(all_rows), source="J")
        kept = _filter_history(all_rows, rmode, dfrom, dto)
        dropped += len(all_rows) - len(kept)
        if all_rows and not kept:
            empty_codes.append(code4)
            job.log("warn", f"  {code4}：指定した日付に日足がありません"
                            f"（この銘柄で取れるのは {_fmt_date(lo)}〜{_fmt_date(hi)}）")
        hist.extend(kept)

        for item in (rec.get("INDEX_INFOMATION") or []):
            if not isinstance(item, dict):
                continue
            r = {"証券コード": code4}
            for name, key in _INDEX_FIELDS:
                r[name] = str(item.get(key, "") or "")
            index_rows.append(r)

        job.rows = len(quotes) + len(hist) + len(index_rows)

    for idx, code4 in enumerate(tickers, 1):
        if job.stop_flag.is_set():
            job.log("warn", "停止要求を受けました。ここまでを保存します")
            break
        job.current = f"{code4}（{idx}/{len(tickers)}）"

        ok = True                 # 失敗した銘柄は「済み」にしない（次回やり直す）
        hits0 = hits.hits         # 原本を読んだだけ（通信なし）の銘柄では待たない
        try:
            rec, raw = _fetch_one(code4, opts=opts, counter=hits)
            if rec is None:
                # 該当なし。捨てずに残して、何が返ったか後から追えるようにする。
                miss += 1
                fail = 0
                none_run.append(code4)
                b._save_raw("JPX株価_該当なし", safe_sheet_name(code4), ".json", raw, 0,
                            source_url=QUOTE_JSON_URL % code4)
                job.log("warn", f"  {code4}：該当データなし")
                if len(none_run) >= NONE_STREAK_STOP:
                    # 相手の断り（リファラーなど）も「該当なし」の形で返る。全銘柄を回り続けない（KI-04）
                    miss -= len(none_run)
                    why = (f"{len(none_run)}銘柄続けて該当なしだったため止めました。相手に断られているか、"
                           f"コードの書式・JSONの形が変わった可能性があります（{none_run[0]}〜{code4}）")
                    job.log("error", f"JPX株価情報：{why}。原本 JPX株価_該当なし を見てください")
                    from . import manifest
                    manifest.failed("JPX株価_連続該当なし", reason=why, source="jpxquote")
                    halted = True
                    break
            else:
                for c in none_run:       # 後ろの銘柄が取れたので、本当に該当なしだった
                    sp.done(c)
                none_run.clear()
                _take(code4, rec, raw)
                fail = 0

        except RuntimeError as e:
            # 429/403 等のアクセス制限 → 即停止
            ok = False
            job.log("error", f"JPX株価情報：{code4} で停止（{e}）")
            failed[code4] = e
            halted = True
            break

        except Exception as e:
            ok = False
            fail += 1
            failed[code4] = e
            job.log("warn", f"  {code4}：取得失敗（{e}）")
            if fail >= 10:
                job.log("error", "JPX株価情報：10銘柄続けて失敗したため停止します")
                halted = True
                break

        job.done = idx
        if idx % 50 == 0:
            job.log("info", f"  {idx}/{len(tickers)}銘柄"
                            f"（現在値{len(quotes)} / 日足{len(hist)} / "
                            f"指標{len(index_rows)}行）")
        # 行数が上限に達していればここでファイルに書き出し、quotes/hist/index_rows を空にする
        # 「該当なし」は、断りでないと分かるまで済みにしない（止めたとき、次回にやり直せるように）
        if ok and not none_run:
            sp.done(code4)
        # 理念1：アクセスしたら必ず待つ。その日の原本を読んだだけの銘柄は通信していないので待たない
        # （以前はここでも待っていて、ログの「短縮 約N分」は実際には短くなっていなかった）
        if idx < len(tickers) and not job.stop_flag.is_set() and hits.hits == hits0:
            time.sleep(sleep)

    if not halted:
        for c in none_run:
            sp.done(c)

    # 一時的なエラー（502・503・接続切れ）で取れなかった銘柄を、最後に1回だけ取り直す。
    # アクセス制限（403・429）や連続失敗で止めたとき・停止ボタンのときは取り直さない。
    again = [c for c, e in failed.items() if chunk.is_transient(e)]
    if again and not halted and not job.stop_flag.is_set():
        wait = chunk.retry_wait_seconds(opts)
        job.log("info", f"JPX株価情報：一時的なエラーで取れなかった {len(again)} 銘柄を、"
                        f"{wait}秒待ってからもう1回だけ取り直します")
        if chunk.wait_before_retry(job, wait):
            got_back = streak = 0
            for code4 in again:
                if job.stop_flag.is_set():
                    break
                job.current = f"{code4}（取り直し）"
                try:
                    rec, raw = _fetch_one(code4, opts=opts, counter=hits)
                except RuntimeError as e:
                    failed[code4] = e
                    job.log("error", f"JPX株価情報：取り直し中に {code4} で停止（{e}）")
                    break
                except Exception as e:
                    failed[code4] = e
                    streak += 1
                    job.log("warn", f"  {code4}：取り直しても取れませんでした（{e}）")
                    if streak >= 5:
                        job.log("warn", "JPX株価情報：取り直しも5件続けて失敗したので、ここでやめます")
                        break
                else:
                    streak = 0
                    got_back += 1
                    failed.pop(code4, None)
                    if rec is None:
                        miss += 1
                        b._save_raw("JPX株価_該当なし", safe_sheet_name(code4), ".json", raw, 0,
                                    source_url=QUOTE_JSON_URL % code4)
                        job.log("warn", f"  {code4}：該当データなし")
                    else:
                        _take(code4, rec, raw)
                    sp.done(code4)
                time.sleep(sleep)                         # 理念1：必ず待つ
            job.log("success" if got_back == len(again) else "info",
                    f"JPX株価情報：取り直し {len(again)} 銘柄のうち {got_back} 銘柄を取れました")

    # 最後まで取れなかった銘柄は「失敗」として残す（画面の失敗の数・取得記録・再実行ボタン）
    for code4, e in failed.items():
        chunk.record_failure(job, code4, e, source="JPX株価", url=QUOTE_JSON_URL % code4)
    if failed:
        job.log("warn", f"JPX株価情報：取れなかった銘柄 {len(failed)} 件"
                        f"（{'・'.join(list(failed)[:10])}{' ほか' if len(failed) > 10 else ''}）。"
                        "「失敗した銘柄だけ再実行」で取り直せます")

    _record_coverage(job, opts, all_n, len(tv) + sp.skipped + taken, miss, len(failed))

    stopped = job.stop_flag.is_set() or job.done < len(tickers)
    if opts.get("jpxquote_tv_batch") and opts.get("want_day") and not tv and not stopped and not failed \
            and all_n >= tvquote.MIN_TARGET:
        tvquote.note_full(opts["want_day"])
    sp.finish(complete=not stopped)

    sheets: dict[str, pd.DataFrame] = {}
    if quotes:
        sheets[SH_Q] = pd.DataFrame(quotes)
    if hist:
        sheets[SH_H] = pd.DataFrame(hist)
    if index_rows:
        sheets[SH_I] = pd.DataFrame(index_rows)
    kf = fields.keys_frame(seen_keys)
    if kf is not None:
        sheets[safe_sheet_name("JPX株価_応答項目一覧")] = kf

    # 項目の選択（未設定なら全項目。キー列は必ず残る）
    for name in (SH_Q, SH_H, SH_I):
        if name in sheets:
            out = fields.dropped(opts, "jpxquote", name, list(sheets[name].columns))
            if out:
                job.log("info", f"JPX株価情報：{name} は選んだ項目だけにしました"
                                f"（外した項目 {len(out)}件：{'・'.join(out[:8])}"
                                f"{'…' if len(out) > 8 else ''}）")
    sheets = fields.apply_frames(opts, "jpxquote", sheets)
    fields.remember("jpxquote", sheets)

    if avail_from or avail_to:
        job.log("info", f"JPX株価情報：取得できた日付の幅は "
                        f"{_fmt_date(avail_from)}〜{_fmt_date(avail_to)}")
    if rmode != "all" and dropped:
        job.log("info", f"JPX株価情報：{_range_note(rmode, dfrom, dto)}に絞り、"
                        f"日足{dropped}行を出力から外しました（原本のJSONには残っています）")
    if empty_codes:
        head = "・".join(empty_codes[:10]) + ("…" if len(empty_codes) > 10 else "")
        job.log("warn", f"JPX株価情報：指定日に日足が無い銘柄が{len(empty_codes)}件（{head}）")

    if hits.note():
        job.log("success", hits.note())
    if sp.note():
        job.log("info", sp.note())

    total_rows = len(quotes) + len(hist) + len(index_rows) + sp.flushed_rows
    if not sheets:
        if sp.parts:                    # 全部を分割ファイルに書き出し終えた形
            job.rows = total_rows
            job.log("success", f"JPX株価情報：合計{total_rows:,}行を"
                               f"{len(sp.parts)}本のファイルに保存しました")
            return {"JPX株価情報": pd.DataFrame(
                [{"結果": f"{len(sp.parts)}本に分割して保存", "合計行数": total_rows,
                  "ファイル": "／".join(os.path.basename(p) for p in sp.parts)}])}
        job.log("warn", "JPX株価情報：取得できた銘柄がありませんでした")
        return {"JPX株価情報": pd.DataFrame([{"Message": "取得なし（該当銘柄なし or 全件失敗）"}])}

    job.rows = total_rows
    done_note = f"（済み {sp.skipped}銘柄は前回ぶん）" if sp.skipped else ""
    job.log("success", f"JPX株価情報：{len(quotes)}銘柄 / 合計{total_rows:,}行を取得しました{done_note}")
    return sheets
