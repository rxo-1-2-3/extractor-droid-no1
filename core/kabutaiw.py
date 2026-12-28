# -*- coding: utf-8 -*-
"""日本証券業協会「株券等貸借取引状況（週間）」を取る。

何のデータか
  会員（証券会社）が行う株券等貸借取引の、銘柄別の週間新規成約高と週末残高。
  取引所の決済機構を通す制度貸借は対象外なので、**一般貸借（相対の貸し借り）**の
  玉がどれだけ出ているかが分かる。空売りの出どころで、踏み上げの材料になる。

  公表は週1回（金曜締め・翌週木曜ごろ発表）。1回で約8,600行、銘柄コードつき、
  数量と金額の前週比まで入っている。

取るもの（3本）
  j … 株券等貸借取引状況表（全体の集計）
  s … 銘柄別 株券等貸借週間新規成約高
  z … 銘柄別 株券等貸借週末残高

日付は推測しない
  URLは files/YYYYMMDD{j,s,z}.xlsx という規則だが、締め日は休日でずれる。
  一覧ページに載っているリンクだけを辿る（無い週を叩いて404を出さない）。
"""

from __future__ import annotations

import re
import urllib.parse

INDEX_URL = "https://www.jsda.or.jp/shiryoshitsu/toukei/kabu-taiw/index.html"

# ファイル名の末尾1文字が中身を表す
KINDS = {
    "j": "株券等貸借取引状況表",
    "s": "銘柄別_週間新規成約高",
    "z": "銘柄別_週末残高",
}
# シート名は31字で切られるので短い名前も持つ（切られると区別がつかなくなる）
SHORT = {"j": "状況", "s": "新規", "z": "残高"}


def sheet_name(date8, kind, sub="", with_year=False):
    """出力シート名。31字に収まり、週・種類・内訳が残るように短くする。

    例: 貸借1127_残高_上場 / 貸借1127_新規_その他 / 貸借1127_状況

    既定は月日だけ。一覧ページに並ぶのは直近22週なので同じ月日は現れない。
    半期アーカイブは2011年からの15年分が混ざり、月日だけだと年をまたいで
    衝突して週が消える（2011-01-07 と 2026-01-07 が同じ名前になる）。
    アーカイブ側は with_year=True で年を入れる。
    既存の名前は下流（仲良し君）が読むので変えない。
    """
    tag = ""
    if sub:
        if "上場" in sub:
            tag = "上場"
        elif "その他" in sub:
            tag = "その他"
        else:
            tag = re.sub(r"[（）()\s]", "", sub)[:8]
            if SHORT.get(kind, "") in tag or "株券等" == tag:
                tag = ""                      # 種類名と同じ意味なら付けない
    stamp = date8 if with_year else date8[4:]
    base = f"貸借{stamp}_{SHORT.get(kind, kind)}"
    return f"{base}_{tag}" if tag else base
_FILE_RE = re.compile(r'href="([^"]*?files/(\d{8})([jsz])\.xlsx)"', re.I)

# 銘柄別の表は2段ヘッダー。上段が項目、下段が 数量/前週比/金額/前週比。
# 「コード」が出てくる行をヘッダー行とみなす（行番号を決め打ちしない）。
_CODE_HEAD = re.compile(r"^(コード|銘柄コード|証券コード)$")


# 一覧ページに並ぶ個別xlsxは**直近5か月ぶん（約22週）しか残らない**。
# それより古い週は半期ごとのzip（2011年1月〜）にしか入っていないので、
# kabutaiw_weeks をいくら増やしても過去には届かない。
# 時系列ファイルは週次の集計値を1ファイルで持つ（2011-01-07〜・約840週）。
FILES_BASE = "https://www.jsda.or.jp/shiryoshitsu/toukei/kabu-taiw/files/"
TIMESERIES_URL = FILES_BASE + "kabutai_jikeiretsu.xlsx"
TIMESERIES_SHEETS = {
    "状況（株券等新規成約高）": "時系列_株券等_新規成約高",
    "状況（株券等週末残高）": "時系列_株券等_週末残高",
    "状況（転換社債型新株予約権付社債新規成約高）": "時系列_転換社債_新規成約高",
    "状況（転換社債型新株予約権付社債週末残高）": "時系列_転換社債_週末残高",
}
# 半期アーカイブ。2011年上期から半期ごとに1本（31本）。
# 大きさは古いものが約15MB・最近のものが約40MB。
ARCHIVE_FIRST_YEAR = 2011
_ARCHIVE_RE = re.compile(r'href="([^"]*?/?((?:19|20)\d{2}(?:01-06|07-12)[^"/]*)\.zip)"', re.I)


def timeseries_on(opts) -> bool:
    """週次集計の時系列（1ファイル・2011年から）も取るか。既定は取る。"""
    v = (opts or {}).get("kabutaiw_timeseries", True)
    return not (v is False or str(v).lower() in ("false", "0", "no", "off"))


def archive_halves(opts) -> int:
    """半期アーカイブzipを何本さかのぼるか。既定0（取らない）。

    1本15〜40MBあるので、既定では取らない。過去の銘柄別明細が要るときだけ
    増やす。大きくなったら core/chunk.py が途中で書き出して続きから再開する。
    """
    try:
        n = int((opts or {}).get("kabutaiw_archives", 0) or 0)
    except (TypeError, ValueError):
        n = 0
    return max(0, min(n, 32))


def archive_urls(html, base=INDEX_URL, limit=None):
    """一覧ページから半期アーカイブのリンクを拾う。新しい順。[(ラベル, URL), …]

    **URLを組み立ててはいけない。** 名前が規則どおりでないものがある。
      ・2011年上期〜2015年上期の9本には `(20150831r)` が付く
        → 201101-06.zip は404で、201101-06(20150831r).zip が本物
      ・当期（まだ締まっていない半期）のzipは存在しない
        → 2026年12月時点の最新は 202601-06.zip で、202607-12.zip は404
    組み立てる作りにしていたら31本のうち10本が404になっていた。
    """
    out, seen = [], set()
    for href, name in _ARCHIVE_RE.findall(html):
        label = name[:9]          # 201101-06(20150831r) → 201101-06（保存名を汚さない）
        if label in seen:
            continue
        seen.add(label)
        out.append((label, urllib.parse.urljoin(base, href)))
    out.sort(key=lambda r: r[0], reverse=True)
    return out[:limit] if limit else out


def read_timeseries(raw):
    """時系列ファイルを読む。{シート名: 表}。見出しが2〜4段あるので下に探す。"""
    import io

    import pandas as pd
    from .utils import read_excel_frames
    out = {}
    try:
        book = read_excel_frames(raw, sheet_name=None, header=None)
    except Exception:
        return out
    for src, name in TIMESERIES_SHEETS.items():
        if src not in book:
            continue
        df = book[src]
        # 「…報告分」が並ぶ列を日付の列とみなし、その行から下を本体にする
        start = None
        for i in range(min(len(df), 30)):
            cell = str(df.iloc[i, 0])
            if "報告分" in cell:
                start = i
                break
        if start is None:
            continue
        body = df.iloc[start:].copy()
        body = body[body.iloc[:, 0].astype(str).str.contains("報告分", na=False)]
        if body.empty:
            continue
        body.columns = [f"列{j}" for j in range(body.shape[1])]
        body = body.rename(columns={"列0": "報告週"})
        out[name] = body.reset_index(drop=True)
        # 元のシートは列名が「列1…列20」のまま（下流が読む名前を変えない）。
        # 見出しの4段（取引所上場銘柄/その他/合計 → 有担保/無担保 → 貸付残高/借入残高 → 数量/金額）を
        # つないだ列名の版を `_整形` として足す（2026-12-16）
        tidy = _timeseries_tidy(df.iloc[:start + len(body) + 5])
        if tidy is not None:
            out[name + "_整形"] = tidy
    return out


def _timeseries_tidy(grid):
    """時系列のシートの見出しをつないだ版。できなければ None。"""
    import pandas as pd
    try:
        from . import headers
        got = headers.rebuild(grid)
    except Exception:
        return None
    if got is None or got.empty:
        return None
    first = got.columns[0]
    got = got[got[first].astype(str).str.contains("報告分", na=False)]
    got = got.rename(columns={first: "報告週"}).reset_index(drop=True)
    if headers.noname(got.columns):
        return None
    for c in got.columns[1:]:
        got[c] = pd.to_numeric(got[c], errors="coerce")
    return got


def weeks_back(opts) -> int:
    """何週分さかのぼるか。既定1（最新のみ）。"""
    try:
        n = int((opts or {}).get("kabutaiw_weeks", 1) or 1)
    except (TypeError, ValueError):
        n = 1
    return max(1, min(n, 52))


def parse_index(html, base=INDEX_URL):
    """一覧ページから (日付, 種類, URL) を新しい順に取り出す。"""
    out, seen = [], set()
    for href, date8, kind in _FILE_RE.findall(html):
        url = urllib.parse.urljoin(base, href)
        key = (date8, kind.lower())
        if key in seen:
            continue
        seen.add(key)
        out.append({"date": date8, "kind": kind.lower(), "url": url,
                    "label": KINDS[kind.lower()]})
    out.sort(key=lambda r: (r["date"], r["kind"]), reverse=True)
    return out


def _header_row(df):
    """「コード」列を含む行を探す。見つからなければ None。"""
    for i in range(min(len(df), 15)):
        row = [str(v).strip() for v in df.iloc[i].tolist()]
        if any(_CODE_HEAD.match(v) for v in row):
            return i
    return None


def tidy(df):
    """2段ヘッダーの表を、1行1レコードの素直な表に直す。

    ・「コード」を含む行をヘッダーにする（行番号は決め打ちしない）
    ・その下の行が 数量/前週比/金額/前週比 の内訳なら、上段と連結した列名にする
    ・コードは5桁で来るので4桁へ正規化し、文字列のまま持つ（634A型を壊さない）
    """
    import pandas as pd

    from . import normalize

    if df is None or df.empty:
        return df
    hi = _header_row(df)
    if hi is None:
        return df

    # 空欄は None のことも NaN のこともある（pandas の版で違う）。None を "None" という列名にしない
    top = ["" if pd.isna(v) else str(v).strip() for v in df.iloc[hi].tolist()]
    sub_row = hi + 1
    sub = (["" if pd.isna(v) else str(v).strip() for v in df.iloc[sub_row].tolist()]
           if sub_row < len(df) else [])
    # 下段が内訳かどうか：「数量」「金額」「前週比」が並んでいるか
    is_sub = sum(1 for v in sub if v in ("数量", "金額", "前週比", "前週比(%)")) >= 3

    # 下段は 数量 / 前週比 / 金額 / 前週比 の順で来る。素直に連結すると
    # 「貸付残高_前週比」が2つでき、2本目が #2 になって何の前週比か分からなくなる。
    # 直前の 数量・金額 を覚えて「貸付残高_金額_前週比」と組み立てる。
    MEASURES = ("数量", "金額", "残高", "株数", "件数")
    names, carry, measure = [], "", ""
    for i, t in enumerate(top):
        if t and t.lower() != "nan":
            if t != carry:
                measure = ""                  # 大項目が変わったら内訳を忘れる
            carry = t
        s = sub[i] if (is_sub and i < len(sub)) else ""
        if s.lower() == "nan":
            s = ""
        if s in MEASURES:
            measure = s
            names.append(f"{carry}_{s}" if carry else s)
        elif s.startswith("前週比") and measure:
            names.append(f"{carry}_{measure}_{s}" if carry else f"{measure}_{s}")
        elif s and s != carry:
            names.append(f"{carry}_{s}" if carry else s)
        else:
            names.append(carry or f"列{i + 1}")

    # それでも同名が残ったときだけ番号を振る（意味が分かる名前を優先）
    used: dict[str, int] = {}
    cols = []
    for n in names:
        used[n] = used.get(n, 0) + 1
        cols.append(n if used[n] == 1 else f"{n}#{used[n]}")

    body = df.iloc[(sub_row + 1) if is_sub else (hi + 1):].copy()
    body.columns = cols
    body = body.dropna(how="all")

    for c in body.columns:                 # 「極　　　洋」→「極洋」。名前で突き合わせるため
        if str(c) in ("銘柄名", "銘柄"):
            body[c] = body[c].map(
                lambda v: re.sub(r"[\s\u3000]+", "", str(v)) if pd.notna(v) else v)

    code_cols = [c for c in body.columns if _CODE_HEAD.match(str(c).split("_")[0])]
    if code_cols:
        col = code_cols[0]
        body.insert(0, "証券コード", normalize.read_codes(body[col].astype(object)))
        body = body[body["証券コード"] != ""]          # 合計行や注記行を落とす
    return body.reset_index(drop=True)


def read_sheets(raw):
    """Excelの全シートをヘッダー無しで読む（2段ヘッダーを自分で処理するため）。"""
    import io

    import pandas as pd

    from . import bulk

    # 新しい週は .xlsx（=zip）だが、半期アーカイブに入っている古い週は
    # 旧 .xls（OLE）。zipでないものに爆弾ガードをかけると BadZipFile で落ちる。
    if raw[:2] == b"PK":
        bulk._zip_bomb_guard(raw)
    from .utils import read_excel_frames
    got = read_excel_frames(raw, sheet_name=None, header=None)   # 旧xlsはxlrdで直接（1.2.0でも読める）
    return got if isinstance(got, dict) else {"": got}


def fetch_kabutaiw(job):
    """モード「株券等貸借 週間」。一覧ページのリンクを辿って取る。"""
    import pandas as pd

    from . import bulk, cache
    from . import manifest
    from .utils import safe_sheet_name

    opts = getattr(job, "opts", {}) or {}
    back = weeks_back(opts)
    hits = cache.Counter("株券等貸借")

    job.log("info", "日本証券業協会から株券等貸借取引状況（週間）を取得します"
                    f"（直近{back}週分・一覧ページのリンクだけを辿ります）")
    try:
        raw = bulk.fetch_public_url(INDEX_URL, timeout=30)
    except Exception as e:
        job.log("error", f"一覧ページが開けません（{e}）")
        return {"株券等貸借": pd.DataFrame([{"エラー": f"一覧ページ取得失敗: {e}"}])}
    bulk._save_raw("jsda_貸借", "一覧", ".html", raw, 0, source_url=INDEX_URL, job=job)

    index_html = raw.decode("utf-8", "replace")
    files = parse_index(index_html)
    if not files:
        job.log("warn", "一覧ページにExcelのリンクがありません（ページの作りが変わった可能性）")
        return {"株券等貸借": pd.DataFrame([{"結果": "リンクなし"}])}

    dates = sorted({f["date"] for f in files}, reverse=True)[:back]
    want = [f for f in files if f["date"] in dates]
    job.log("info", f"対象 {len(want)}ファイル（公表日 {'・'.join(dates)}）")

    job.total = len(want)
    job.done = 0
    payload: dict[str, pd.DataFrame] = {}
    total = 0
    fresh = []                          # 一覧ページ側の週（アーカイブを積むときDBにも入れる）

    for i, f in enumerate(want, 1):
        if job.stop_flag.is_set():
            job.log("warn", "停止要求により中断しました")
            break
        sheet = f"貸借{f['date']}_{f['label']}"
        if not bulk._included(job, sheet) and not bulk._included(job, f["label"]):
            continue
        try:
            body = cache.load("jsda_貸借", safe_sheet_name(sheet), ".xlsx", opts=opts)
            if body:
                hits.hit(float(opts.get("sleep_min", 1.5) or 1.5))
            else:
                hits.miss()
                body = bulk.fetch_public_url(f["url"], timeout=60)
                bulk._save_raw("jsda_貸借", sheet, ".xlsx", body, 0,
                               source_url=f["url"], job=job)
            frames = read_sheets(body)
            fresh.append((f["date"], f["kind"], frames))
            for sub, df in frames.items():
                out = tidy(df)
                name = safe_sheet_name(sheet_name(f["date"], f["kind"], sub))
                if out.empty:
                    # その週、この区分に行が無いだけ。元ファイル側の都合で、
                    # 取得が失敗したわけではない。失敗に数えると本当の失敗が埋もれる。
                    payload[name] = pd.DataFrame(
                        [{"結果": "該当なし（その週はこの区分に行がありません）"}])
                    job.log("info", f"{f['label']}／{sub} — 該当なし（元ファイルに行が無い）")
                    manifest.none_today(name, source="jsda_貸借",
                                        reason="元ファイルにこの区分の行が無い")
                    continue
                payload[name] = out
                total += len(out)
                job.log("success", f"{f['label']}{('／' + sub) if sub else ''}"
                                   f" — {len(out):,}行 → {name}")
        except Exception as e:
            job.log("error", f"{sheet} の取得に失敗: {e}")
            payload[safe_sheet_name(sheet)] = pd.DataFrame([{"エラー": str(e)}])
            manifest.failed(safe_sheet_name(sheet), reason=str(e), source="jsda_貸借")
        job.done = i

    # 週次集計の時系列（2011年から約830週。1ファイルで済む）
    if timeseries_on(opts) and not job.stop_flag.is_set():
        try:
            body = cache.load("jsda_貸借", "時系列", ".xlsx", opts=opts)
            if body:
                hits.hit(float(opts.get("sleep_min", 1.5) or 1.5))
            else:
                hits.miss()
                body = bulk.fetch_public_url(TIMESERIES_URL, timeout=90)
                bulk._save_raw("jsda_貸借", "時系列", ".xlsx", body, 0,
                               source_url=TIMESERIES_URL, job=job)
            frames = read_timeseries(body)
            for name, df in frames.items():
                payload[safe_sheet_name(name)] = df.astype(str)
                total += len(df)
            if frames:
                weeks = max(len(d) for d in frames.values())
                job.log("success", f"時系列：{len(frames)}表・{weeks}週分"
                                   "（個別ファイルは直近5か月しか残らないので、"
                                   "過去はこちらから取ります）")
            else:
                job.log("warn", "時系列ファイルの形が変わった可能性があります")
        except Exception as e:
            job.log("warn", f"時系列の取得はスキップ（{e}）")

    # 半期アーカイブzip（銘柄別の明細。1本15〜40MBあるので既定では取らない）
    halves = archive_halves(opts)
    if halves and not job.stop_flag.is_set():
        _store_recent(job, fresh, opts)
        _fetch_archives(job, payload, halves, opts, hits, index_html)

    if hits.note():
        job.log("success", hits.note())
    job.rows = total
    if not payload:
        return {"株券等貸借": pd.DataFrame([{"結果": "取得なし"}])}
    job.log("success", f"株券等貸借：合計 {total:,}行")
    return payload


def _store_recent(job, fresh, opts):
    """一覧ページ側の直近の週も、アーカイブと同じDBに入れる（DBを最新の週まで続ける）。"""
    from . import lendstore
    if not fresh:
        return
    con = lendstore.connect(opts.get("kabutaiw_db"))
    try:
        n = 0
        for date8, kind, frames in fresh:
            key = f"list/{date8}{kind}"
            rows = 0
            for sub, df in frames.items():
                if kind == "j":
                    rows += lendstore.ingest_status(con, date8, df)
                else:
                    rows += lendstore.ingest_frame(con, date8, kind,
                                                   lendstore.market_of(sub), tidy(df))
            lendstore.mark(con, key, date8, kind, rows, src="一覧ページ")
            n += rows
        con.commit()
        job.log("info", f"直近の週（一覧ページ側）{n:,}行もDBに入れました")
    except Exception as e:
        job.log("warn", f"直近の週をDBに入れられませんでした（{e}）")
    finally:
        con.close()


def _archive_body(job, label, url, opts, hits):
    """半期アーカイブzipの中身。**過去の半期は変わらない**ので、
    以前どの日に取った原本でも使う（毎回1GB近く取り直さない）。"""
    from . import bulk, cache
    body = cache.load("jsda_貸借", f"アーカイブ{label}", ".zip", opts=opts) \
        or cache.load_any("jsda_貸借", f"アーカイブ{label}", ".zip", opts=opts)
    if body:
        hits.hit(float(opts.get("sleep_min", 1.5) or 1.5))
        return body, True
    hits.miss()
    body = bulk.fetch_public_url(url, timeout=300)
    bulk._save_raw("jsda_貸借", f"アーカイブ{label}", ".zip", body, 0, source_url=url, job=job)
    return body, False


def _fetch_archives(job, payload, halves, opts, hits, index_html=""):
    """半期アーカイブzipを開いて、中の週別の明細を SQLite（core/lendstore）に積む。

    1本15〜40MB・中に週×3種で約78ファイル、全31本で約1,300万行ある。
    **表（xlsx）には入らない**（Excelは1シート104万行まで）ので、出力には
    取り込み状況の表だけを出し、明細は data/jsda_lending.sqlite に置く。
    一度読んだファイルは files 表に記録して二度読まない（2回目からは新しい週だけ）。
    """
    import io
    import zipfile

    import pandas as pd

    from . import lendstore

    urls = archive_urls(index_html, limit=halves)
    if not urls:
        job.log("warn", "一覧ページに半期アーカイブのリンクが見つかりません")
        return 0
    job.log("info", f"半期アーカイブを {len(urls)}本さかのぼります"
                    f"（{urls[-1][0]}〜{urls[0][0]}・1本15〜40MB）。"
                    "明細は data/jsda_lending.sqlite に積みます")
    con = lendstore.connect(opts.get("kabutaiw_db"))
    added, skipped, bad, local = 0, 0, [], 0
    report = []
    job.total, job.done = len(urls), 0
    try:
        for ai, (label, url) in enumerate(urls, 1):
            if job.stop_flag.is_set():
                job.log("warn", "停止要求により中断しました（読んだところまでは積んであります）")
                break
            job.current = f"アーカイブ {label}"
            got = 0
            try:
                body, was_local = _archive_body(job, label, url, opts, hits)
                local += was_local
                with zipfile.ZipFile(io.BytesIO(body)) as zf:
                    # 古い半期は .xls、最近の半期は .xlsx。両方拾う。
                    names = sorted(n for n in zf.namelist()
                                   if n.lower().endswith((".xls", ".xlsx")))
                    todo = [n for n in names if not lendstore.loaded(con, f"{label}/{n}")]
                    skipped += len(names) - len(todo)
                    job.log("info", f"  {label}: 中のファイル {len(names)}本"
                                    + (f"（うち {len(names) - len(todo)}本は読み込み済み）"
                                       if len(todo) < len(names) else "")
                                    + ("・手元の原本を使用" if was_local else ""))
                    for n in todo:
                        if job.stop_flag.is_set():
                            break
                        base = n.rsplit("/", 1)[-1].rsplit(".", 1)[0]
                        date8, kind = base[:8], base[8:9].lower()
                        if not date8.isdigit() or kind not in KINDS:
                            continue
                        try:
                            frames = read_sheets(zf.read(n))
                        except Exception as e:
                            bad.append(n)
                            if len(bad) <= 5:
                                job.log("warn", f"  {n} を読めません（{e}）")
                            continue
                        rows = 0
                        for sub, df in frames.items():
                            if kind == "j":
                                rows += lendstore.ingest_status(con, date8, df)
                            else:
                                rows += lendstore.ingest_frame(
                                    con, date8, kind, lendstore.market_of(sub), tidy(df))
                        lendstore.mark(con, f"{label}/{n}", date8, kind, rows, src=label)
                        got += rows
                con.commit()
            except Exception as e:
                job.log("error", f"アーカイブ {label} の取得に失敗: {e}")
                bad.append(label)
            report.append({"半期": label, "読んだ行数": got})
            added += got
            job.done = ai
            job.rows = (job.rows or 0) + got
    finally:
        con.commit()
        sp = lendstore.span(con)
        summ = lendstore.summary(con)
        con.close()
    if len(bad) > 5:
        job.log("warn", f"  ほかに {len(bad) - 5}本 読めませんでした")
    if local:
        job.log("info", f"  {local}本は以前取った原本を使いました（通信なし）")
    if skipped:
        job.log("info", f"  {skipped:,}ファイルは前回までに読み込み済みなので飛ばしました")
    job.log("success", f"アーカイブ：今回 {added:,}行を積みました。"
                       f"DBの中身 {sp['rows']:,}行・{sp['codes']:,}銘柄"
                       f"（{sp['from'] or '—'}〜{sp['to'] or '—'}）")
    if not summ.empty:
        payload[lendstore.SUMMARY_SHEET] = summ
    if bad:
        payload["貸借アーカイブ_読めなかったもの"] = pd.DataFrame({"ファイル": bad})
    return added
