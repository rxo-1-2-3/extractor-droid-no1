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


def sheet_name(date8, kind, sub=""):
    """出力シート名。31字に収まり、週・種類・内訳が残るように短くする。

    例: 貸借1127_残高_上場 / 貸借1127_新規_その他 / 貸借1127_状況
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
    base = f"貸借{date8[4:]}_{SHORT.get(kind, kind)}"
    return f"{base}_{tag}" if tag else base
_FILE_RE = re.compile(r'href="([^"]*?files/(\d{8})([jsz])\.xlsx)"', re.I)

# 銘柄別の表は2段ヘッダー。上段が項目、下段が 数量/前週比/金額/前週比。
# 「コード」が出てくる行をヘッダー行とみなす（行番号を決め打ちしない）。
_CODE_HEAD = re.compile(r"^(コード|銘柄コード|証券コード)$")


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

    top = [str(v).strip() for v in df.iloc[hi].tolist()]
    sub_row = hi + 1
    sub = ([str(v).strip() for v in df.iloc[sub_row].tolist()]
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

    bulk._zip_bomb_guard(raw)                 # xlsx=zip。展開前に爆弾ガード
    got = pd.read_excel(io.BytesIO(raw), sheet_name=None, header=None)
    return got if isinstance(got, dict) else {"": got}


def fetch_kabutaiw(job):
    """モード「株券等貸借 週間」。一覧ページのリンクを辿って取る。"""
    import pandas as pd

    from . import bulk, cache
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

    files = parse_index(raw.decode("utf-8", "replace"))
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
            for sub, df in frames.items():
                out = tidy(df)
                name = safe_sheet_name(sheet_name(f["date"], f["kind"], sub))
                payload[name] = out
                total += len(out)
                job.log("success", f"{f['label']}{('／' + sub) if sub else ''}"
                                   f" — {len(out):,}行 → {name}")
        except Exception as e:
            job.log("error", f"{sheet} の取得に失敗: {e}")
            payload[safe_sheet_name(sheet)] = pd.DataFrame([{"エラー": str(e)}])
        job.done = i

    if hits.note():
        job.log("success", hits.note())
    job.rows = total
    if not payload:
        return {"株券等貸借": pd.DataFrame([{"結果": "取得なし"}])}
    job.log("success", f"株券等貸借：合計 {total:,}行")
    return payload
