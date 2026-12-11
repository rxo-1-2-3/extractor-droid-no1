"""JAX（Japan Alternative Market）の株式相場表。銘柄別の四本値。

置き場所。
    https://www.japanalternativex.co.jp/files/daily_quotes_reports/
        ohlc-report-{YYYYMMDD}.pdf

**Referer が無いと403になる。** 以前「アクセス制限なので見送る」と書いたのは
GET に Referer を付けていなかったためで、制限ではなかった。
統計情報ページ（/ja/market-info）から辿るのが本来の経路なので、
そのページを Referer に入れる。

中身は1日1本・約70ページのPDF。1ページ目が種類別の合計で、2ページ目から
銘柄別が並ぶ。列はこうなっている。

    上場株券等の種類等 産業部⾨ コード 銘柄名
      ［前⽇ナイトタイム・セッション］始値 ⾼値 安値 終値
      ［デイタイム・セッション］      始値 ⾼値 安値 終値
      総売買数量（株、⼝） 総売買代⾦

**JAXの夜間の四本値はここにしかない。** `/api/web/instruments/.../list/csv/`
は基準値段と制限値幅だけで、約定値は入っていない。

解析は表の枠線ではなく行の文字列から行う（枠線が無く、銘柄名に空白が
入るため）。コードを見つけ、末尾10個の数値から逆算して銘柄名を決める。
"""
from __future__ import annotations

import re

HOST = "https://www.japanalternativex.co.jp"
REFERER = f"{HOST}/ja/market-info"
URL_TMPL = HOST + "/files/daily_quotes_reports/ohlc-report-{ymd}.pdf"
BACK_DAYS = 10          # 当日分が出ていなければ、さかのぼる営業日数の上限
SHEET = "JAX_株式相場表"

COLUMNS = ("種類", "産業部門", "コード", "銘柄名",
           "夜_始値", "夜_高値", "夜_安値", "夜_終値",
           "昼_始値", "昼_高値", "昼_安値", "昼_終値",
           "総売買数量", "総売買代金")
_NUM_TAIL = 10          # 行の末尾に並ぶ数値の個数（四本値×2＋数量＋代金）
_CODE_RE = re.compile(r"^[0-9]{3}[0-9A-Z]$")
# 数値、または「-」（その日その区分で売買が無かった印）
_VAL_RE = re.compile(r"^(?:[-−―]|[0-9][0-9,]*(?:\.[0-9]+)?)$")


def url_for(ymd):
    """{YYYYMMDD} を入れたURL。"""
    return URL_TMPL.format(ymd=str(ymd).replace("-", ""))


def headers():
    """Referer が要る。付けないと403。"""
    from .bulk import HEADERS
    return {**HEADERS, "Referer": REFERER}


def _val(tok):
    """'-' は None、数値は float。読めなければ None。"""
    t = (tok or "").strip().replace(",", "")
    if not t or t in ("-", "−", "―"):
        return None
    try:
        return float(t)
    except ValueError:
        return None


def parse_line(line):
    """銘柄1行を辞書に。銘柄別の行でなければ None。

    「株券 建設業 1721 コムシスホールディングス - - - - 5,509.1 … 6,000 33,289,280」
    銘柄名に空白が入るので、コードの位置と末尾10個の数値から挟んで決める。
    """
    toks = (line or "").split()
    if len(toks) < 4 + _NUM_TAIL:
        return None
    ci = next((i for i, t in enumerate(toks[:4]) if _CODE_RE.match(t)), None)
    if ci is None:
        return None                      # 小計行・見出し行
    tail = toks[-_NUM_TAIL:]
    if not all(_VAL_RE.match(t) for t in tail):
        return None
    name = " ".join(toks[ci + 1:len(toks) - _NUM_TAIL]).strip()
    if not name:
        return None
    row = {
        "種類": toks[0] if ci >= 1 else "",
        "産業部門": toks[ci - 1] if ci >= 2 else "",
        "コード": toks[ci],
        "銘柄名": name,
    }
    for key, tok in zip(COLUMNS[4:], tail):
        row[key] = _val(tok)
    return row


def parse_pdf(raw, progress=None):
    """PDFの全ページから銘柄別の行を取り出す。[辞書, …]

    progress(済, 全体) を渡すと途中で呼ぶ。この相場表は72ページあり、
    解析に十数秒かかる。何も出ないと壊れたと思われるので進捗を出せるようにした。
    """
    import io

    import pdfplumber
    out, seen = [], set()
    with pdfplumber.open(io.BytesIO(raw)) as pdf:
        pages = pdf.pages
        total = len(pages)
        every = max(1, total // 20)
        for i, page in enumerate(pages, 1):
            if progress and (i % every == 0 or i == total):
                try:
                    progress(i, total)
                except Exception:
                    progress = None      # 進捗の失敗で解析を止めない
            for line in (page.extract_text() or "").splitlines():
                row = parse_line(line)
                if not row:
                    continue
                key = (row["コード"], row["種類"])
                if key in seen:          # ページ跨ぎの重複
                    continue
                seen.add(key)
                out.append(row)
    return out


def report_date(raw):
    """表紙に入っている日付（YYYY-MM-DD）。読めなければ None。

    1ページ目の見出しは文字が二重に重なって出る
    （「22002266年年1122⽉⽉99⽇⽇」）ので、重なりをほどいてから読む。
    """
    import io

    import pdfplumber
    try:
        with pdfplumber.open(io.BytesIO(raw)) as pdf:
            head = (pdf.pages[0].extract_text() or "").splitlines()[:3]
    except Exception:
        return None
    for line in head:
        flat = _undouble(line)
        m = re.search(r"(\d{4})年\s*(\d{1,2})[⽉月]\s*(\d{1,2})[⽇日]", flat)
        if m:
            return f"{m.group(1)}-{int(m.group(2)):02d}-{int(m.group(3)):02d}"
    return None


def _undouble(text):
    """「22002266年年」のように1文字ずつ重なった文字列をほどく。"""
    out = []
    i = 0
    s = text or ""
    while i < len(s):
        if i + 1 < len(s) and s[i] == s[i + 1]:
            out.append(s[i])
            i += 2
        else:
            out.append(s[i])
            i += 1
    return "".join(out)


def to_frame(rows):
    import pandas as pd
    if not rows:
        return pd.DataFrame(columns=list(COLUMNS))
    return pd.DataFrame(rows, columns=list(COLUMNS))


def _note_frame(message):
    """取れなかったことを1行の表にする。

    payload に入れずに返すと、台帳からシートごと消えて「黙って抜けた」ことに
    気づけない。12-10版にあった JAX_株式相場表 が12-11版から消え、失敗の記録も
    無かったのがこれ。取れなくても行き先は残す。
    """
    import pandas as pd
    return pd.DataFrame([{"結果": str(message)}])


def fetch(job, payload, hits=None):
    """直近の相場表を1本取って payload に入れる。取れた行数を返す。"""
    from datetime import date, timedelta

    from . import bulk, cache
    from .utils import is_business_day
    opts = getattr(job, "opts", {}) or {}
    if not bulk._included(job, SHEET):
        return 0
    day, tried = date.today(), 0
    while tried <= BACK_DAYS:
        if not is_business_day(day):
            day -= timedelta(days=1)
            continue
        tried += 1
        ymd = day.strftime("%Y%m%d")
        u = url_for(ymd)
        try:
            body = cache.load("jax", f"株式相場表_{ymd}", ".pdf", opts=opts)
            if body:
                if hits:
                    hits.hit(float(opts.get("sleep_min", 1.5) or 1.5))
            else:
                if hits:
                    hits.miss()
                body = bulk.fetch_public_url(u, timeout=120, headers=headers())
                bulk._save_raw("jax", f"株式相場表_{ymd}", ".pdf", body, 0,
                               source_url=u, job=job)
        except Exception as e:
            why = str(e)
            # 404 は「その日の分がまだ出ていない」。前営業日に下がる。
            if "404" in why:
                day -= timedelta(days=1)
                continue
            # 403 は先方が断っている。日付を変えても同じなので、
            # 10営業日ぶん叩き直さずにここで止める（叩き続けるのは迷惑だし、
            # 迂回もしない）。黙って消えないよう、失敗として記録に残す。
            from . import manifest
            if "403" in why or "アクセス制限" in why:
                job.log("warn", f"{SHEET}: 配信元が断っています（{why}）。"
                                "日付を変えても同じなのでここで止めます")
                manifest.failed(SHEET, reason=why, url=u, source="jax", status=403)
                payload[SHEET] = _note_frame(f"取得できませんでした（{why}）")
                return 0
            job.log("error", f"{SHEET}: {why}")
            manifest.failed(SHEET, reason=why, url=u, source="jax")
            payload[SHEET] = _note_frame(f"取得できませんでした（{why}）")
            return 0
        rows = parse_pdf(body, progress=bulk.pdf_progress(job, SHEET))
        if not rows:
            from . import manifest
            job.log("warn", f"{SHEET}: PDFの形が変わった可能性があります（{ymd}）")
            manifest.failed(SHEET, reason=f"PDFから1行も取れない（{ymd}）",
                            url=u, source="jax")
            payload[SHEET] = _note_frame(f"PDFの形が変わった可能性があります（{ymd}）")
            return 0
        df = to_frame(rows)
        inner = report_date(body) or f"{ymd[:4]}-{ymd[4:6]}-{ymd[6:]}"
        payload[f"{SHEET}_{inner}"[:31]] = df.astype(str)
        night = int(df["夜_終値"].notna().sum())
        job.log("success", f"{SHEET}（{inner}）— {len(df)} 銘柄"
                           f"／うち夜間に約定 {night} 銘柄")
        return len(df)
    from . import manifest
    job.log("warn", f"{SHEET}: 直近{BACK_DAYS}営業日ぶんが見つかりません")
    manifest.failed(SHEET, reason=f"直近{BACK_DAYS}営業日ぶんが見つからない",
                    source="jax")
    payload[SHEET] = _note_frame(
        f"直近{BACK_DAYS}営業日ぶんの相場表が見つかりませんでした")
    return 0
