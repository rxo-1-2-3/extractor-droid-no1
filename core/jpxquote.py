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
import re
from typing import Any

import pandas as pd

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
#   7-10 は**推定**。根拠は次の3点。信用残高かどうかは実機で未確認。
#     ・値が入るのは週1回で、ほぼ金曜（信用残高の公表サイクルと一致）
#     ・列7×終値 ≒ 列9、列8×終値 ≒ 列10 が全47行で成立（株数と金額の対）
#     ・列7の中位値2,700に対し列8は116,100（売残より買残が大きいのが通常）
#   売と買の割り当てはこの大小関係からの推定なので、取得後に信用残高モードの
#   数字と突き合わせて確認したい。
_HIST_COLUMNS = ("日付", "始値", "高値", "安値", "終値", "売買高", "備考コード",
                 "信用売残", "信用買残", "信用売残金額", "信用買残金額")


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


def _fetch_one(code4: str) -> tuple[dict[str, Any] | None, bytes]:
    """1銘柄ぶんのJSONを取得して (レコード, 生バイト) を返す。"""
    b = _b()
    url = QUOTE_JSON_URL % code4
    raw = b.fetch_public_url(url, headers={                 # 1.5秒ゲートは内部で厳守
        "Referer": "https://quote.jpx.co.jp/jpxhp/main/index.aspx"
                   "?F=stock_detail&disptype=information&qcode=%s" % code4,
        "Accept": "application/json, text/javascript, */*",
    })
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


def fetch_jpxquote(job):
    """JPX株価情報（公式JSON）から現在値・日足・投資指標を取得する。

    opts: max_tickers / sleep_min
    出力シート: JPX株価_現在値 / JPX株価_日足 / JPX株価_投資指標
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

    job.total = len(tickers)
    job.done = 0
    job.log("info", f"JPX株価情報：{len(tickers)}銘柄を取得開始"
                    f"（{sleep:.1f}秒間隔・公式/標準UA/認証なし）")

    _check_notice(job, tickers[0])                    # 配信停止・遅延のお知らせを1回だけ確認
    time.sleep(sleep)

    quotes: list[dict[str, str]] = []
    hist: list[dict[str, str]] = []
    index_rows: list[dict[str, str]] = []
    miss = fail = 0

    for idx, code4 in enumerate(tickers, 1):
        if job.stop_flag.is_set():
            job.log("warn", "停止要求を受けました。ここまでを保存します")
            break
        job.current = f"{code4}（{idx}/{len(tickers)}）"

        try:
            rec, raw = _fetch_one(code4)
            if rec is None:
                # 該当なし。捨てずに残して、何が返ったか後から追えるようにする。
                miss += 1
                fail = 0
                b._save_raw("JPX株価_該当なし", safe_sheet_name(code4), ".json", raw, 0,
                            source_url=QUOTE_JSON_URL % code4)
                job.log("warn", f"  {code4}：該当データなし")
                if not quotes and miss == 20:
                    job.log("error", "JPX株価情報：20銘柄続けて該当なし。"
                                     "コードの書式かJSONの仕様が変わった可能性があります"
                                     f"（いま送っているコード例: {code4}）")
            else:
                b._save_raw("JPX株価", safe_sheet_name(code4), ".json", raw, 1,
                            source_url=QUOTE_JSON_URL % code4)
                row = {"証券コード": code4}
                for name, key in _QUOTE_FIELDS:
                    row[name] = str(rec.get(key, "") or "")
                quotes.append(row)

                hist.extend(_history_rows(code4, rec.get("A_HISTDAYL", "")))

                for item in (rec.get("INDEX_INFOMATION") or []):
                    if not isinstance(item, dict):
                        continue
                    r = {"証券コード": code4}
                    for name, key in _INDEX_FIELDS:
                        r[name] = str(item.get(key, "") or "")
                    index_rows.append(r)

                fail = 0
                job.rows = len(quotes) + len(hist) + len(index_rows)

        except RuntimeError as e:
            # 429/403 等のアクセス制限 → 即停止
            job.log("error", f"JPX株価情報：{code4} で停止（{e}）")
            break

        except Exception as e:
            fail += 1
            job.log("warn", f"  {code4}：取得失敗（{e}）")
            if fail >= 10:
                job.log("error", "JPX株価情報：10銘柄続けて失敗したため停止します")
                break

        job.done = idx
        if idx % 50 == 0:
            job.log("info", f"  {idx}/{len(tickers)}銘柄"
                            f"（現在値{len(quotes)} / 日足{len(hist)} / "
                            f"指標{len(index_rows)}行）")
        if idx < len(tickers) and not job.stop_flag.is_set():
            time.sleep(sleep)                             # 理念1：必ず待つ

    sheets: dict[str, pd.DataFrame] = {}
    if quotes:
        sheets[safe_sheet_name("JPX株価_現在値")] = pd.DataFrame(quotes)
    if hist:
        sheets[safe_sheet_name("JPX株価_日足")] = pd.DataFrame(hist)
    if index_rows:
        sheets[safe_sheet_name("JPX株価_投資指標")] = pd.DataFrame(index_rows)

    total_rows = len(quotes) + len(hist) + len(index_rows)
    if not sheets:
        job.log("warn", "JPX株価情報：取得できた銘柄がありませんでした")
        return {"JPX株価情報": pd.DataFrame([{"Message": "取得なし（該当銘柄なし or 全件失敗）"}])}

    job.rows = total_rows
    job.log("success", f"JPX株価情報：{len(quotes)}銘柄 / 合計{total_rows}行を取得しました")
    return sheets
