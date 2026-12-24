# -*- coding: utf-8 -*-
"""
JPX クオート一括（全上場銘柄の当日スナップショット）。

理念2：公式（JPX）が配布している JSON を直接取る。画面スクレイピングではない。
理念1：1ページ取るごとに必ず待つ（SLEEP_FLOOR 以上）。並列化しない。
理念3：1ページ取るごとに indicators へ即コミットする。

取得先（公式・JSON）:
  https://quote.jpx.co.jp/jpxhp/jcgi/wrap/qjsonp.aspx?F=ctl/stock_list
    &key3=<33業種コードをカンマ区切り> &page=<n> &refindex=+TTCODE &maxdisp=25

応答の形（section1.data[] の1件＝1銘柄）:
  TTCODE2 証券コード / FLLN 銘柄名(日) / FLLNE 銘柄名(英) / LISS_CNV 市場区分
  JSEC 33業種コード / JSEC_CNV 33業種名 / ZXD 日付(YYYY/MM/DD)
  DPP 現在値 / DPPT 時刻 / DYWP 前日比 / DYRP 前日比% / DV 売買代金(推定・未確認)
  PER / PBR / ROE
  section1.hitcount 総件数 / pagecount 総ページ数 / recordcount 1ページ件数

【実物確認：応答JSONの構造（ユーザー提供の実レスポンス）】
【未確認：DV の単位（百万円と推定）/ EXDV・PSTS の意味 / maxdisp を25超に上げられるか】
"""

import json
import re
import time
import urllib.parse
import urllib.request

import pandas as pd

from . import cache, chunk, fields, store
from .settings import UA
from .utils import safe_sheet_name, to_num

# qjsonp.aspx の F=ctl/stock_list を固定で叩く。callback を付けないので応答は純JSON。
JQUOTE_URL = "https://quote.jpx.co.jp/jpxhp/jcgi/wrap/qjsonp.aspx"

# 33業種コード（全市場。ユーザー提供の追加リクエストURLと同一の並び）
JQUOTE_SECTORS = (
    "0050,1050,2050,3050,3100,3150,3200,3250,3300,3350,3400,3450,3500,3550,"
    "3600,3650,3700,3750,3800,4050,5050,5100,5150,5200,5250,6050,6100,7050,"
    "7100,7150,7200,8050,9050,9999"
)

_HEADERS = {
    "User-Agent": UA,
    "Referer": "https://quote.jpx.co.jp/",
    "Accept": "application/json,text/javascript,*/*",
}


def _page_url(page, maxdisp):
    qs = urllib.parse.urlencode({
        "F": "ctl/stock_list",
        "key3": JQUOTE_SECTORS,
        "page": page,
        "refindex": "+TTCODE",
        "maxdisp": maxdisp,
    })
    return f"{JQUOTE_URL}?{qs}"


def _parse(raw):
    """応答バイト列を純JSONとして読む（callback(...) 包みも剥がす）。"""
    text = raw.decode("utf-8", errors="replace").lstrip()
    if not text.startswith("{"):
        lo, hi = text.find("{"), text.rfind("}")
        if lo < 0 or hi < 0:
            raise ValueError("JSONを取り出せません")
        text = text[lo:hi + 1]
    return json.loads(text)


def _fetch_page(page, maxdisp, timeout=30, opts=None, counter=None):
    """stock_list の1ページ分を取り、純JSONとして読む。

    理念4：同じ日に取った原本が output/raw に残っていればそれを読み、通信しない。
    理念3：取った原本はページ単位でそのまま残す。
    """
    sheet = f"p{int(page):03d}"
    if opts is not None:
        cached = cache.load("JPXクオート", sheet, ".json", opts=opts)
        if cached:
            try:
                js = _parse(cached)
                if counter is not None:
                    counter.hit(float((opts or {}).get("sleep_min", 2.0) or 2.0))
                return js
            except Exception:
                pass
    if counter is not None:
        counter.miss()
    qs = urllib.parse.urlencode({
        "F": "ctl/stock_list",
        "key3": JQUOTE_SECTORS,
        "page": page,
        "refindex": "+TTCODE",   # urlencode が +TTCODE を %2BTTCODE にする
        "maxdisp": maxdisp,
    })
    url = f"{JQUOTE_URL}?{qs}"
    req = urllib.request.Request(url, headers=_HEADERS)
    with urllib.request.urlopen(req, timeout=timeout) as res:
        raw = res.read()
    js = _parse(raw)                     # 読めない応答は原本を残さずここで落とす
    try:
        from .bulk import _save_raw
        n = len(((js.get("section1") or {}).get("data")) or [])
        _save_raw("JPXクオート", sheet, ".json", raw, n, source_url=url)
    except Exception:
        pass                             # 原本保存の失敗で抽出は止めない
    return js


def _iso(zxd):
    """'2026/10/02' → '2026-10-02'。読めなければ None。"""
    s = (zxd or "").strip().replace("/", "-")
    parts = s.split("-")
    if len(parts) == 3 and parts[0].isdigit():
        return f"{int(parts[0]):04d}-{int(parts[1]):02d}-{int(parts[2]):02d}"
    return None


# 出力列（確実なものだけ日本語列にする。DV は単位未確認のため推定名で残す）
# 注意：stock_list API は始値/高値/安値/終値/出来高/時価総額/財務を返さない。それらは jquote_detail で取る。
# 表に出しているJSONキー（これ以外が応答に入っていたら「応答項目一覧」に出す）
_MAPPED_KEYS = ("TTCODE2", "FLLN", "FLLNE", "LISS_CNV", "JSEC", "JSEC_CNV", "ZXD",
                "DPP", "DPPT", "DYWP", "DYRP", "DV", "PER", "PBR", "ROE")

JQUOTE_COLS = ["証券コード", "銘柄名", "銘柄名(英)", "市場区分", "33業種", "日付", "時刻",
               "現在値", "前日比", "前日比(%)", "DV_売買代金推定",
               "PER", "PBR", "ROE"]


def _row_from_record(r):
    code = str(r.get("TTCODE2") or "").strip()
    if not code:
        return None, None, None
    d = _iso(r.get("ZXD"))
    name = (r.get("FLLN") or "").strip() or None
    name_en = (r.get("FLLNE") or "").strip() or None
    market = (r.get("LISS_CNV") or "").strip() or None
    sector = (r.get("JSEC_CNV") or "").strip() or None

    out = {
        "証券コード": code,
        "銘柄名": name,
        "銘柄名(英)": name_en,
        "市場区分": market,
        "33業種": sector,
        "日付": d,
        "時刻": (r.get("DPPT") or "").strip() or None,
        "現在値": to_num(r.get("DPP")),
        "前日比": to_num(r.get("DYWP")),
        "前日比(%)": to_num(r.get("DYRP")),
        "DV_売買代金推定": to_num(r.get("DV")),
        "PER": to_num(r.get("PER")),
        "PBR": to_num(r.get("PBR")),
        "ROE": to_num(r.get("ROE")),
    }
    # indicators へ入れる payload（daily モードと同じ器。証券コードはキーで持つ）
    payload = {k: v for k, v in out.items() if k != "証券コード"}
    # 銘柄マスター更新用（COALESCEで既存属性は消えない）
    stock = {"code": code, "name": name, "market": market, "sector33": sector}
    return out, (d, name, payload), stock


def fetch_jquote(job):
    """JPXクオートAPIで全上場銘柄の当日スナップショットを取る。"""
    opts = getattr(job, "opts", {}) or {}
    maxdisp = int(opts.get("jquote_maxdisp", 25) or 25)
    sleep = max(float(opts.get("sleep_min", 2.0) or 2.0), 1.5)   # 理念1：下限1.5秒
    max_pages = int(opts.get("jquote_max_pages", 300) or 300)    # 暴走よけの上限

    hits = cache.Counter("JPXクオート")
    seen_keys: dict = {}

    # 1ページ目で総ページ数を知る
    try:
        first = _fetch_page(1, maxdisp, opts=opts, counter=hits)
    except Exception as e:
        job.log("error", f"JPXクオート：1ページ目を取得できません（{e}）")
        chunk.record_failure(job, "1ページ目", e, source="JPXクオート", url=_page_url(1, maxdisp))
        return {"エラー": pd.DataFrame([{"エラー": f"取得失敗: {e}"}])}

    sec = first.get("section1") or {}
    pagecount = int(sec.get("pagecount") or 1)
    hitcount = int(sec.get("hitcount") or 0)
    pages = min(pagecount, max_pages)
    job.total = pages                                   # 進捗バーをページ基準にする
    job.done = 1
    job.current = f"1/{pages}ページ"
    job.log("info", f"JPXクオート：全{hitcount:,}銘柄 / {pagecount}ページ"
                    f"（1ページ{maxdisp}件・{sleep:.1f}秒間隔で取得）")

    rows, ind_n, stock_recs, data_date = [], 0, [], None
    failed = {}        # 取れなかったページ（「2ページ目」など）→ 理由（最後に失敗として残す。KI-28）
    halted = False

    def _absorb(section):
        nonlocal ind_n, data_date
        got = 0
        for rec in (section.get("data") or []):
            if len(seen_keys) < 400:      # 応答に何が入っているかを拾う（高値・安値の有無など）
                fields.collect_keys(seen_keys, rec, mapped_keys=_MAPPED_KEYS)
            out, ind, stock = _row_from_record(rec)
            if out is None:
                continue
            rows.append(out)
            stock_recs.append(stock)
            d, name, payload = ind
            if d:
                store.upsert_indicator(out["証券コード"], d, name, payload, source="J")  # 理念3：即コミット（JPX印）
                ind_n += 1
                data_date = data_date or d
            got += 1
        return got

    _absorb(sec)

    for pno in range(2, pages + 1):
        if job.stop_flag.is_set():
            job.log("warn", "停止要求を受けました。ここまでを保存します")
            break
        time.sleep(sleep)                                   # 理念1：必ず待つ
        try:
            js = _fetch_page(pno, maxdisp, opts=opts, counter=hits)
        except Exception as e:
            failed[f"{pno}ページ目"] = e
            if chunk.is_access_limit(e):                     # 403・429：ここで止める（理念1）
                job.log("error", f"JPXクオート：{pno}ページ目でアクセス制限のため止めます（{e}）")
                halted = True
                break
            job.log("warn", f"JPXクオート：{pno}ページ目を飛ばします（{e}）")
            continue
        n = _absorb(js.get("section1") or {})
        job.done = pno                                      # 進捗を更新（画面/ターミナルに反映）
        job.rows = len(rows)
        job.current = f"{pno}/{pages}ページ"
        if pno % 20 == 0 or pno == pages:
            job.log("info", f"  {pno}/{pages}ページ（累計 {len(rows):,}銘柄）")
        if n == 0:                                          # データが尽きたら終了
            break

    # 一時的なエラーで飛ばしたページは、最後に1回だけ取り直す。だめなら失敗として残す（KI-28）
    def _page_no(key):
        return int(re.match(r"\d+", key).group(0))

    def _again(key):
        _absorb(_fetch_page(_page_no(key), maxdisp, opts=opts, counter=hits).get("section1") or {})

    chunk.retry_transient(job, failed, _again, label="JPXクオート", opts=opts, sleep=sleep, halted=halted)
    job.rows = len(rows)
    chunk.record_failures(job, failed, source="JPXクオート", label="JPXクオート",
                          url_of=lambda key: _page_url(_page_no(key), maxdisp),
                          hint="今日のうちにもう一度動かすと、取れたページは保存した原本から読み、"
                               "取れなかったページだけ取りに行きます（設定「原本を再利用して通信しない」がオンのとき。既定オン）")

    # 銘柄マスターの名前・市場・業種を補充（既存の17業種・規模区分は消えない）
    try:
        store.upsert_stocks(stock_recs)
    except Exception as e:
        job.log("warn", f"銘柄マスターの更新で警告（{e}）")

    job.log("info", f"JPXクオート：{len(rows):,}銘柄を取得（指標DBへ {ind_n:,} 件保存"
                    f"／データ日付 {data_date or '不明'}）")
    if hits.note():
        job.log("success", hits.note())
    if not rows:
        return {"JPXクオート": pd.DataFrame([{"Message": "データなし"}])}

    name = safe_sheet_name("JPXクオート")
    out = {name: pd.DataFrame(rows, columns=JQUOTE_COLS)}
    kf = fields.keys_frame(seen_keys)
    if kf is not None:
        out[safe_sheet_name("JPXクオート_応答項目一覧")] = kf
        extra = [r["キー"] for r in seen_keys.values() if r["表に出している"] == "いいえ"]
        if extra:
            job.log("info", f"JPXクオート：表に出していない項目が応答に {len(extra)}件ありました"
                            f"（{'・'.join(extra[:12])}{'…' if len(extra) > 12 else ''}）。"
                            f"「応答項目一覧」シートに値の例つきで出しています")
    gone = fields.dropped(opts, "jquote", name, JQUOTE_COLS)
    if gone:
        job.log("info", f"JPXクオート：選んだ項目だけにしました"
                        f"（外した項目：{'・'.join(gone[:8])}{'…' if len(gone) > 8 else ''}）")
    out = fields.apply_frames(opts, "jquote", out)
    fields.remember("jquote", out)
    return out


# ── JPXクオート 詳細（銘柄ごとの公式ページ：現在値・投資指標・決算・財務・CF・時系列）──
# 公式確認済みエンドポイント（コンソール実測）:
#   詳細      : index.aspx?f=stock_detail&qcode=<code>
#   時系列    : index.aspx?f=stock_detail&disptype=historical&qcode=<code>
# いずれも静的HTMLに表が入るため read_html で取る。時系列OHLCは prices(JPX印)へ格納し、
# 他の表（投資指標・決算・財務・各種指標・CF）はそのままシートで残す（データを捨てない）。
JQUOTE_DETAIL_PAGE = "https://quote.jpx.co.jp/jpxhp/main/index.aspx"
_HIST_KEYS = ("日付", "始値", "高値", "安値", "終値", "売買高")


def _detail_html(code, disptype=None, timeout=30):
    params = {"f": "stock_detail", "qcode": str(code)}
    if disptype:
        params["disptype"] = disptype
    url = f"{JQUOTE_DETAIL_PAGE}?{urllib.parse.urlencode(params)}"
    req = urllib.request.Request(url, headers=_HEADERS)
    with urllib.request.urlopen(req, timeout=timeout) as res:
        return res.read().decode("utf-8", errors="replace")


def _read_tables(html):
    import io as _io
    try:
        return pd.read_html(_io.StringIO(html))
    except Exception:
        return []


def _is_hist(df):
    cells = {str(x) for x in list(df.columns)} | {
        str(df.iloc[0, i]) for i in range(df.shape[1])} if len(df) else set()
    return ("日付" in cells or "Date" in cells) and "売買高" in cells and "終値" in cells


def _hist_rows(df):
    """日付/始値/高値/安値/終値/売買高 の表 → prices行の配列。ヘッダーが1行目にある場合も対応。"""
    d = df.copy()
    if "日付" not in [str(c) for c in d.columns]:          # 先頭行が見出し
        d.columns = [str(x) for x in d.iloc[0]]
        d = d.iloc[1:]
    d.columns = [str(c).strip() for c in d.columns]
    col = {k: k for k in _HIST_KEYS if k in d.columns}
    if "日付" not in col or "終値" not in col:
        return []
    rows = []
    for _, r in d.iterrows():
        ds = _iso(str(r.get("日付", "")).replace("-", "/"))
        if not ds:
            continue
        rows.append({"date": ds, "open": to_num(r.get("始値")), "high": to_num(r.get("高値")),
                     "low": to_num(r.get("安値")), "close": to_num(r.get("終値")),
                     "volume": to_num(r.get("売買高")), "adj_close": None})
    return rows


def fetch_jquote_detail(job):
    """指定銘柄のJPX公式詳細（現在値・時系列・投資指標）を取得する。既定オフ。
    銘柄は job.tickers（コード）で指定。値は詳細ページが使う公式JSONから取る（KI-03）。
    時系列OHLCは prices(JPX印)へ格納する。JSONが取れない銘柄だけ前のやり方（HTMLの表）。"""
    opts = getattr(job, "opts", {}) or {}
    codes = [str(t).split(".")[0].strip() for t in (getattr(job, "tickers", None) or [])
             if str(t).strip() and str(t).strip().upper() != "BULK"]
    codes = [c for c in codes if c]
    if not codes:
        return {"エラー": pd.DataFrame([{"メッセージ": "銘柄コードを指定してください（例 1301,7203）"}])}
    sleep = max(float(opts.get("sleep_min", 2.0) or 2.0), 1.5)   # 理念1：下限1.5秒
    payload, price_n = {}, 0
    failed = {}        # 取れなかった銘柄 → 理由（最後に失敗として残す。KI-28）
    halted = False
    hits = cache.Counter("JPXクオート詳細")
    accessed = True    # 直前の銘柄で通信したか。原本を読んだだけなら次の銘柄の前に待たない

    def _one(code):
        """1銘柄を取る。何も取れず途中でエラーがあったら、その例外を出す。アクセス制限は RuntimeError。"""
        nonlocal price_n, accessed
        accessed = True
        h0 = hits.hits
        before = len(payload)
        errs = []
        # 詳細ページ（index.aspx?f=stock_detail）は見出しだけの器で、値は stock_detail.js が
        # 公式のJSONを取って入れている。HTMLの表を読むと値がすべて「-」になった（KI-03）。
        # そのJSON（JPX株価情報と同じもの）を1回取れば、現在値・日足・投資指標がそろう。
        # JSONが取れないときだけ、前のやり方（HTMLの表）で取る。
        try:
            done, n = _detail_from_json(job, code, opts, payload, counter=hits)
        except RuntimeError:                                   # 429/403 等：止める（回り道しない）
            raise
        except Exception as e:
            done, n = False, 0
            errs.append(e)
            job.log("warn", f"{code}: 公式JSONを読めませんでした（{str(e)[:60]}）。詳細ページの表で取ります")
        price_n += n
        if done and not errs and hits.hits > h0:
            accessed = False          # その日の JPX株価情報の原本を読んだだけ（通信なし）
        if not done:
            if hits.hits == h0:       # 通信した直後だけ待つ（原本を読んだだけなら待たない）
                time.sleep(sleep)
            accessed = True
            price_n += _detail_from_html(job, code, sleep, payload, errs)
        limit = next((e for e in errs if chunk.is_access_limit(e)), None)
        if limit is not None:
            raise RuntimeError(f"アクセス制限（{limit}）")
        if len(payload) == before and errs:
            raise errs[-1]

    # 進み具合は銘柄で数える（画面の「対象 4504 件」とそろえる。1銘柄で2回取るので
    # 以前は 9008 と出て、PowerShell と画面がずれていた）
    job.total = len(codes)
    job.done = 0
    for ci, code in enumerate(codes):
        if job.stop_flag.is_set():
            job.log("warn", "停止要求を受けました。ここまでを保存します")
            break
        job.current = code
        try:
            _one(code)
        except RuntimeError as e:                              # 429/403 等：止める（回り道しない）
            job.log("error", f"{code}: アクセス制限のため止めます（{str(e)[:80]}）")
            failed[code] = e
            halted = True
            break
        except Exception as e:
            failed[code] = e
            job.log("warn", f"{code}: 取得失敗（{str(e)[:60]}）")
        job.done = ci + 1
        job.rows = sum(len(v) for v in payload.values())
        if ci < len(codes) - 1 and not job.stop_flag.is_set() and accessed:
            time.sleep(sleep)        # 理念1：通信したら必ず待つ

    # 一時的なエラー（502・503・接続切れ）の銘柄は、最後に1回だけ取り直す。だめなら失敗として残す（KI-28）
    chunk.retry_transient(job, failed, _one, label="JPXクオート詳細", opts=opts, sleep=sleep, halted=halted)
    if hits.note():
        job.log("success", hits.note())
    job.rows = sum(len(v) for v in payload.values())
    chunk.record_failures(job, failed, source="JPXクオート詳細", label="JPXクオート詳細",
                          url_of=lambda c: f"{JQUOTE_DETAIL_PAGE}?"
                                           + urllib.parse.urlencode({"f": "stock_detail", "qcode": str(c)}))
    if not payload:
        return {"JPXクオート詳細": pd.DataFrame([{"結果": "取得なし"}])}
    job.log("info", f"JPXクオート詳細：{len(codes)}銘柄 / prices へ {price_n} 行（JPX印）")
    return payload


def _detail_from_json(job, code, opts, payload, counter=None):
    """公式JSONから <code>_現在値・<code>_時系列・<code>_投資指標 を作る。
    返り値は（取れたか, prices に入れた日数）。
    counter（cache.Counter）を渡すと、その日の原本を読んだだけ（通信なし）かを数える。"""
    from . import jpxquote as jq
    code4 = jq._canon_code(code)
    rec, raw = jq._fetch_one(code4, opts=opts, counter=counter)
    if rec is None:
        job.log("warn", f"{code}: 公式JSONに該当データがありません")
        return False, 0
    jq._b()._save_raw("JPX株価", safe_sheet_name(code4), ".json", raw, 1,
                      source_url=jq.QUOTE_JSON_URL % code4)
    row = {"証券コード": code4}
    for name, key in jq._QUOTE_FIELDS:
        row[name] = str(rec.get(key, "") or "")
    jq._fill_market(row, rec)
    payload[f"{code}_現在値"] = pd.DataFrame([row])
    hist = jq._history_rows(code4, rec.get("A_HISTDAYL", ""))
    n = 0
    if hist:
        h = pd.DataFrame(hist)
        payload[f"{code}_時系列"] = h.drop(columns=["証券コード"])
        rows = []
        for r in hist:
            ds = _iso(str(r.get("日付", "")).replace("-", "/"))
            if not ds:
                continue
            rows.append({"date": ds, "open": to_num(r.get("始値")), "high": to_num(r.get("高値")),
                         "low": to_num(r.get("安値")), "close": to_num(r.get("終値")),
                         "volume": to_num(r.get("売買高")), "adj_close": None})
        if rows:
            n = store.upsert_prices(code, rows, source="J")       # JPX優先で格納
    idx = []
    for item in (rec.get("INDEX_INFOMATION") or []):
        if isinstance(item, dict):
            r = {"証券コード": code4}
            for name, key in jq._INDEX_FIELDS:
                r[name] = str(item.get(key, "") or "")
            idx.append(r)
    if idx:
        payload[f"{code}_投資指標"] = pd.DataFrame(idx)
    job.log("success", f"{code}: 公式JSONから 現在値・時系列 {len(hist)} 日・投資指標 {len(idx)} 行")
    return True, n


def _detail_from_html(job, code, sleep, payload, errs=None):
    """前のやり方：詳細ページのHTMLの表を読む（値が「-」になることがある。KI-03）。prices に入れた日数を返す。
    errs（リスト）を渡すと、取れなかったときの例外をそこへ足す。アクセス制限（403・429）ならそこでやめる。"""
    n = 0
    try:
        htabs = _read_tables(_detail_html(code, "historical"))
        hist = next((t for t in htabs if _is_hist(t)), None)
        rows = _hist_rows(hist) if hist is not None else []
        if rows:
            n = store.upsert_prices(code, rows, source="J")
            payload[f"{code}_時系列"] = pd.DataFrame(rows).rename(columns={
                "date": "日付", "open": "始値", "high": "高値", "low": "安値",
                "close": "終値", "volume": "売買高"}).drop(columns=["adj_close"])
            job.log("success", f"{code}: 時系列 {len(rows)} 日をJPX印で保存")
    except Exception as e:
        job.log("warn", f"{code}: 時系列取得に失敗（{str(e)[:60]}）")
        if errs is not None:
            errs.append(e)
        if chunk.is_access_limit(e):
            return n                                        # 403・429：次のページは取りに行かない
    time.sleep(sleep)                                       # 理念1：必ず待つ
    try:
        for ti, t in enumerate(_read_tables(_detail_html(code)), 1):
            if t is None or t.empty or _is_hist(t):
                continue
            payload[f"{code}_詳細{ti}"] = t.astype(str)
        job.log("success", f"{code}: 詳細ページの表を保存")
    except Exception as e:
        job.log("warn", f"{code}: 詳細取得に失敗（{str(e)[:60]}）")
        if errs is not None:
            errs.append(e)
    return n
