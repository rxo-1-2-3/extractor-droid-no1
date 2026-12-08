# -*- coding: utf-8 -*-
"""
証券コードをキーに、取得済みの全データを1枚の表へ横結合する。

  入力： output/raw/<日付>/ に保存された一括DLファイル（bulk_files に登録済み）
        ＋ SQLite の indicators / prices / margins 最新値
  出力： 1行1銘柄のマスター表

列の規約（2026-10 改訂）:
  - すべての値の列に「取得元の頭文字」を接頭辞として付ける。
      J = JPX（クオートAPI・一括DL配布ファイル）
      Y = Yahoo!ファイナンス
      N = 日証金   P = Japannext PTS   S = JSDA
  - 各ソースごとに「いつの値か」が分かる日付列を1本添える
      （DB由来 = 〇_株価_日付 など / 一括DL由来 = 〇_取得日）
  - 列の並びは A列（左）ほど優先。JPX(J) を左、Yahoo(Y) を右に寄せる。
"""

import os
import re
import datetime

import pandas as pd

from . import store
from .utils import bare_code

CODE_KEYS = ("コード", "証券コード", "銘柄コード", "銘柄", "Local Code", "Code", "LocalCode")

# ソース名 → 頭文字
SRC_INITIAL = {"jpx": "J", "taisyaku": "N", "pts": "P", "jsda": "S",
               "jax": "X", "odx": "O", "yahoo": "Y"}
# 列の並び順の優先度（小さいほど左）。JPXが最優先、Yahooは右。
INIT_PRIORITY = {"J": 0, "N": 1, "P": 2, "O": 3, "S": 4, "X": 5, "Y": 9}


def _initial(source):
    return SRC_INITIAL.get(str(source).lower(), str(source)[:1].upper() or "X")


def _clean(s):
    return str(s).strip().replace("\n", "").replace("　", "")


def _canon_code(v):
    """証券コードの表記ゆれを統一してマージキーにする。
    5桁の数字（＝4桁コード＋末尾チェック桁。JPXの一部配布で付く 13010 等）は先頭4桁へ。
    それ以外（4桁数字 1301 / 4桁英数 130A / .T 付き 7203.T）は bare_code の結果のまま。
    これで『1301』と『13010』が同一銘柄として1行に揃う（コードのみ行の交互ズレ対策）。"""
    c = bare_code(_clean(v))
    if re.fullmatch(r"\d{5}", c):
        return c[:4]
    return c


# ── 品質レポート：結合中に「黙って捨てない」ための記録係（提案の採用部分） ──────
#   ① 同名列は捨てずに一意化して保持      ② コード不正の行は除外するが件数・例を記録
#   ③ キー重複は先頭採用だが『値の競合』を記録  ④ 最終マスターを自動採点（未来日・重複0件）
class _QA:
    """1回の結合で検出した品質問題を集める（捨てる代わりに記録）。"""
    def __init__(self):
        self.items = []

    def add(self, kind, target, count=0, detail=""):
        self.items.append({"種別": kind, "対象": str(target), "件数": int(count or 0),
                           "詳細": str(detail)[:300]})

    def frame(self):
        if not self.items:
            return pd.DataFrame([{"種別": "OK", "対象": "—", "件数": 0,
                                  "詳細": "記録すべき品質問題は検出されませんでした"}])
        return pd.DataFrame(self.items, columns=["種別", "対象", "件数", "詳細"])


def _unique_columns(df, qa=None, where=""):
    """同名列を『捨てずに』一意化する（2つ目以降に __2,__3… を付ける）。件数を記録。"""
    seen, out, extra = {}, [], 0
    for c in df.columns:
        if c in seen:
            seen[c] += 1
            out.append(f"{c}__{seen[c]}")
            extra += 1
        else:
            seen[c] = 1
            out.append(c)
    if extra and qa is not None:
        names = "／".join(k for k, v in seen.items() if v > 1)
        qa.add("同名列を一意化(保持)", where, extra, f"重複列: {names}")
    df = df.copy()
    df.columns = out
    return df


def _dedup_keep_report(df, keys, qa=None, where=""):
    """キー重複を先頭採用で1行に集約。捨てる前に件数と『値の競合』を記録する。"""
    if df is None or getattr(df, "empty", True):
        return df
    dmask = df.duplicated(subset=keys, keep=False)
    if dmask.any():
        dups = df[dmask]
        try:
            n_groups = dups.groupby(keys, dropna=False).ngroups
        except Exception:
            n_groups = dups.drop_duplicates(subset=keys).shape[0]
        collapsed = len(dups) - n_groups                 # 実際に落ちる行数
        val_cols = [c for c in df.columns if c not in keys]
        conflict = 0
        if val_cols:
            try:
                for _, g in dups.groupby(keys, dropna=False):
                    if len(g[val_cols].astype(str).drop_duplicates()) > 1:
                        conflict += 1
            except Exception:
                conflict = -1
        if qa is not None and collapsed > 0:
            qa.add("キー重複を先頭採用で集約", f"{where} [{'+'.join(keys)}]", collapsed,
                   f"重複{n_groups}キー / 値が競合 {conflict}キー（競合は先頭を採用）")
    return df.drop_duplicates(subset=keys)


_TAG_TRIM = re.compile(r"^[A-Za-z]:|#\d+$")


def _suffix_from_tag(tag):
    """結合元の名札から、列名に付ける短い出所名を作る。

    `P:銘柄ディレクトリ_昼U#0` → `銘柄ディレクトリ_昼U`
    これを `#2` の代わりに使う。`P_Upper Price Limit#2` では
    どちらの板の値か分からず、東証の2倍の値を素の列名で掴む事故が起きる。
    """
    s = _TAG_TRIM.sub("", str(tag or "").strip())
    s = re.sub(r"[\s　]+", "", s)
    return s[:28]


def _merge_keep(master, df, keys, tag="", qa=None):
    """列名が衝突しても列を捨てず、衝突した列に出所名を付けて outer 結合する。

    build_* の `c not in master.columns` 除外による列消失（後続フレームの同名列・取得日が
    黙って消える問題）を防ぐ。どの出所の何列を退避したかは品質レポートに記録する。
    名前は `列_出所`（出所が分からないときだけ従来の `列#2`）。"""
    existing = set(master.columns)
    suffix = _suffix_from_tag(tag)
    ren = {}
    for c in df.columns:
        if c in keys or c not in existing:
            continue
        nc = f"{c}_{suffix}" if suffix else ""
        if not nc or nc in existing or nc in ren.values():
            n = 2
            nc = f"{c}#{n}"
            while nc in existing or nc in ren.values():
                n += 1
                nc = f"{c}#{n}"
        ren[c] = nc
    if ren and qa is not None:
        qa.add("結合時の列衝突を保持", tag, len(ren),
               "／".join(f"{k}→{v}" for k, v in list(ren.items())[:8]))
    df2 = df.rename(columns=ren) if ren else df
    return master.merge(df2, on=keys, how="outer")


_SECTOR_COLS = re.compile(r"33業種|17業種|業種名|業種$|Sector")


def _tidy_master(master, qa, job=None, label=""):
    """最後の仕上げ。四本値を1系統にし、業種名の綴りを揃える。

    ・和名と英名の四本値が並ぶと、片方が1.63%しか埋まらない列になる（掴むと空）。
      空欄を相手の値で埋めて1列にする。値が両方ある行は元の和名側のまま。
    ・「ガラス・土石製品」と「ガラス土石製品」が同じ列に混ざると業種で集計できない。
      中黒と末尾「業」を無視したキーで同じものを1つの綴りに寄せる。
    どちらも列は消しても意味は消さない（統合した内容は品質レポートに残す）。
    """
    from . import normalize

    master, notes = normalize.unify_ohlc(master)
    for note in notes[:40]:
        qa.add("四本値の列名を統合", label or "マスター", 0, note)
    if notes and job is not None:
        job.log("info", f"四本値の列名を統合しました（{len(notes)}件）"
                        f"：和名と英名が別列だと片方が空のまま残るため")

    for col in [c for c in master.columns if _SECTOR_COLS.search(str(c))]:
        before = master[col].dropna().astype(str).nunique()
        master[col] = normalize.unify_sector_column(master[col])
        after = master[col].dropna().astype(str).nunique()
        if after < before:
            qa.add("業種名の表記を統一", col, before - after,
                   f"{before}種 → {after}種（中黒・末尾「業」の有無を吸収）")
            if job is not None:
                job.log("info", f"{col}：表記ゆれを統一して {before}種 → {after}種")
    return master


_LIMIT_UPPER = re.compile(r"Upper\s*Price\s*Limit|ストップ高|上限値|制限値幅.*上")
_LIMIT_LOWER = re.compile(r"Lower\s*Price\s*Limit|ストップ安|下限値|制限値幅.*下")
_LIMIT_BASE = re.compile(r"Base\s*Price|基準値段|基準価格")


def _audit_price_limits(master, qa, job=None):
    """値幅の列が「どの市場の値幅か」を見て、東証ルールの正解列を足す。

    Japannext の U-Market（DAYU）は、同社の公表資料で制限値幅が東証の約2倍と
    定められている。データが壊れているのではなく、東証の値ではない。
    ストップ高・ストップ安の判定にそのまま使うと必ず外れるので、
      ・どの列がどちらの値幅かを品質レポートに書く
      ・基準値段から東証ルールで計算した正解列（東証ストップ高／安）を足す
    の2つをやる。列は消さない（理念3）。
    """
    from . import normalize

    cols = list(master.columns)
    base_cols = [c for c in cols if _LIMIT_BASE.search(str(c))]
    if not base_cols:
        return
    ups = [c for c in cols if _LIMIT_UPPER.search(str(c))]
    los = [c for c in cols if _LIMIT_LOWER.search(str(c))]
    base = base_cols[0]

    # どの値幅列がどちらの市場のものか（先頭200行で判定）
    head = master.head(200)
    for up, lo in zip(ups or [None] * len(los), los or [None] * len(ups)):
        verdicts: dict[str, int] = {}
        for _, row in head.iterrows():
            v = normalize.classify_limit(row.get(base),
                                         row.get(up) if up else None,
                                         row.get(lo) if lo else None)
            if v != "判定不能":
                verdicts[v] = verdicts.get(v, 0) + 1
        if not verdicts:
            continue
        top = max(verdicts, key=verdicts.get)
        label = " / ".join(x for x in (up, lo) if x)
        qa.add("値幅の出どころ", label, verdicts[top], top)
        if top.startswith("東証の約2倍") and job is not None:
            job.log("warn", f"値幅注意：{label} は東証の約2倍です"
                            f"（U-Marketの制限値幅。ストップ高安の判定には使えません）。"
                            f"東証ルールの値は『東証ストップ高／東証ストップ安』列を見てください")

    # 東証ルールの正解列（基準値段から計算。通信なし）
    calc = master[base].map(normalize.tse_limit_columns)
    if calc.notna().any():
        for key in ("東証値幅", "東証ストップ高", "東証ストップ安"):
            master[key] = calc.map(lambda d: (d or {}).get(key))
        qa.add("東証ルールで値幅を計算", base, int(calc.notna().sum()),
               "東証値幅／東証ストップ高／東証ストップ安 を追加")


_FUTURE_SKIP = re.compile(r"予定|予想")


def _check_quality(master, qa, keys):
    """最終マスターの自動採点：未来日の検出と、キー重複が0件かの確認。"""
    if master is None or getattr(master, "empty", True) or qa is None:
        return
    today = datetime.date.today().isoformat()
    for c in master.columns:
        cs = str(c)
        if _FUTURE_SKIP.search(cs):                      # 「決算発表予定」等は未来で正常
            continue
        if cs == "日付" or cs.endswith("日付") or cs.endswith("取得日"):
            s = master[c].astype(str)
            fut = s[s.str.match(r"^\d{4}-\d{2}-\d{2}$", na=False) & (s > today)]
            if len(fut):
                qa.add("基準日が未来", c, len(fut), f"例: {fut.iloc[0]}（本日 {today}）")
    dup = int(master.duplicated(subset=keys).sum())
    qa.add("マスターのキー重複", "+".join(keys), dup,
           "0件＝OK" if dup == 0 else "重複が残存（要確認）")


def _read_csv_raw(path):
    """不揃い(列数バラバラ)のCSVでも header=None 相当で読む。最大列数に合わせて埋める。"""
    import csv
    import io
    text = None
    for enc in ("cp932", "utf-8-sig", "utf-8"):
        try:
            with open(path, encoding=enc) as f:
                text = f.read()
            break
        except UnicodeDecodeError:
            continue
    if text is None:
        with open(path, encoding="cp932", errors="replace") as f:
            text = f.read()
    rows = list(csv.reader(io.StringIO(text)))
    if not rows:
        return None
    w = max(len(r) for r in rows)
    return pd.DataFrame([r + [""] * (w - len(r)) for r in rows])


def _read_bulk_file(path):
    """一括DL原本を header=None の DataFrame 群にする。
    PDF等の非表はスキップ、.xls は xlrd 経由、CSVは不揃い許容で読む。"""
    ext = os.path.splitext(path)[1].lower()
    if ext not in (".csv", ".xls", ".xlsx", ".xlsm"):
        return []                                   # PDF・txt・dat等は表でないので読まない
    if ext == ".csv":
        df = _read_csv_raw(path)
        return [df] if df is not None else []
    from .utils import read_excel_bytes
    with open(path, "rb") as f:
        raw = f.read()
    try:
        return [read_excel_bytes(raw, path, header=None)]   # .xls も xlrd.open_workbook で読める
    except Exception:
        head = raw.lstrip()[:16].lower()                    # 拡張子はxlsでも実体がHTML/PDFのことがある
        if head[:5] == b"%pdf-":
            return []                                       # PDFは表でないのでスキップ
        if head[:1] == b"<" or b"<!doc" in head or b"<htm" in head:
            from .clean import best_html_table              # 福証等：HTML配信からデータ表を拾う
            df = best_html_table(raw)
            return [df] if df is not None else []
        return []


def _find_header(df):
    """上から20行を走査して、本当の見出し行を探す。見つからなければ0行目。"""
    for i in range(min(20, len(df))):
        vals = [_clean(v) for v in df.iloc[i].values]
        if any(v in CODE_KEYS for v in vals):
            out = df.iloc[i + 1:].reset_index(drop=True)
            out.columns = [v if v else f"col_{j}" for j, v in enumerate(vals)]
            return out
    return None


def _code_column(df):
    for c in df.columns:
        if _clean(c) in CODE_KEYS:
            return c
    return None


def _prefix_values(df, initial):
    """証券コード以外の全列に頭文字接頭辞を付ける（J_ / Y_ など）。"""
    return df.rename(columns={c: f"{initial}_{_clean(c)}"
                              for c in df.columns if c != "証券コード"})


def _normalize_frame(df, initial, fetched_on=None, qa=None):
    """一括DL配布ファイルの1シートを正規化し、頭文字接頭辞と取得日列を付ける。
    同名列は捨てずに一意化し、コード不正の行は除外するが件数・例を品質レポートへ記録する。"""
    df = _find_header(df)
    if df is None:
        return None
    ccol = _code_column(df)
    if not ccol:
        return None
    df = df.rename(columns={ccol: "証券コード"})
    _orig = df["証券コード"].astype(str)
    df["証券コード"] = _orig.map(_canon_code)
    if qa is not None:                                   # 5桁→4桁の変換履歴を記録（Point3）
        chg = _orig[(_orig != df["証券コード"]) & _orig.str.fullmatch(r"\d{5}")]
        if len(chg):
            qa.add("コード正規化(5桁→4桁)", initial, len(chg),
                   "例: " + ",".join(f"{o}→{o[:4]}" for o in chg.head(5)))
    valid = df["証券コード"].str.match(r"^(?:\d{3}[0-9A-Za-z]|\d{5})$", na=False)
    bad = df[~valid]
    bad = bad[bad["証券コード"].astype(str).str.strip().ne("")]      # 空欄は除外対象に数えない
    if len(bad) and qa is not None:
        qa.add("コード不正で除外", initial, len(bad),
               "例: " + ",".join(bad["証券コード"].astype(str).head(5)))
    df = df[valid]
    if df.empty:
        return None
    df = _unique_columns(df, qa, f"{initial}:正規化")               # 同名列を捨てずに一意化
    df = _prefix_values(df, initial)
    if fetched_on:                                   # いつ配布された原本か
        df[f"{initial}_取得日"] = fetched_on
    return _dedup_keep_report(df, ["証券コード"], qa, f"{initial}:正規化")


def _db_frame(rows, initial, category, latest=True, qa=None):
    """DBの行配列を 1銘柄1行 にして、頭文字接頭辞と日付列を付ける。"""
    if not rows:
        return None
    d = pd.DataFrame(rows)
    # payload由来で衝突する列（「日付」「証券コード」）を先に落とす
    d = d.drop(columns=["日付", "証券コード"], errors="ignore")
    d = _unique_columns(d, qa, f"{initial}:{category}").reset_index(drop=True)
    if latest and "date" in d.columns:
        d = d.sort_values("date").groupby("code").tail(1)
    d["証券コード"] = d["code"].map(_canon_code)
    # name（銘柄名）は先頭の属性列と重複するので落とす
    d = d.drop(columns=["code", "updated_at", "source", "name"], errors="ignore")
    date_col = f"{initial}_{category}_日付"
    d = d.rename(columns={"date": date_col})
    # 日付列以外の値に頭文字接頭辞
    d = d.rename(columns={c: f"{initial}_{c}" for c in d.columns
                          if c not in ("証券コード", date_col)})
    return _dedup_keep_report(d, ["証券コード"], qa, f"{initial}:{category}")


def _from_db(as_of=None, qa=None):
    frames = []

    # 指標（indicators）は source 別に分割。J=JPXクオート / Y=Yahoo（旧データのNULLはYとみなす）
    ind = store.fetch_indicators(latest_only=True)
    if ind:
        buckets = {}
        for r in ind:
            init = "J" if str(r.get("source") or "").upper() == "J" else "Y"
            buckets.setdefault(init, []).append(r)
        for init in ("J", "Y"):                       # J を先に
            if buckets.get(init):
                f = _db_frame(buckets[init], init, "指標", latest=False, qa=qa)
                if f is not None:
                    frames.append((f"{init}:指標", f))

    pr = store.fetch_prices(end=as_of)
    if pr:
        f = _db_frame(pr, "Y", "株価", qa=qa)
        if f is not None:
            frames.append(("Y:株価", f))

    mg = store.fetch_margins(end=as_of)
    if mg:
        f = _db_frame(mg, "Y", "信用", qa=qa)
        if f is not None:
            frames.append(("Y:信用", f))
    return frames


def _ts_frame(rows, initial, start=None, end=None, qa=None):
    """DBの行配列を (証券コード, 日付) をキーにした時系列フレームにする。
    日付はキーとして残し、値だけに頭文字接頭辞を付ける。"""
    if not rows:
        return None
    d = pd.DataFrame(rows)
    if "date" not in d.columns:
        return None
    # payload由来で衝突する列を先に落とす（indicatorsのpayloadに「日付」「証券コード」が入る）
    d = d.drop(columns=["日付", "証券コード"], errors="ignore")
    d = _unique_columns(d, qa, f"{initial}:時系列").reset_index(drop=True)
    d["証券コード"] = d["code"].map(_canon_code)
    d = d.rename(columns={"date": "日付"})
    d = d.drop(columns=["code", "updated_at", "source", "name"], errors="ignore")
    if start:
        d = d[d["日付"] >= start]
    if end:
        d = d[d["日付"] <= end]
    if d.empty:
        return None
    d = d.rename(columns={c: f"{initial}_{c}" for c in d.columns
                          if c not in ("証券コード", "日付")})
    return _dedup_keep_report(d, ["証券コード", "日付"], qa, f"{initial}:時系列")


def build_timeseries(job, start=None, end=None):
    """(証券コード, 日付) をキーにした時系列マスターを作る。
    DBの prices / margins / indicators を日付でそろえて横に並べる（全履歴）。"""
    if start or end:
        job.log("info", f"期間 {start or '最古'}〜{end or '最新'} の時系列マスターを作ります")

    qa = _QA()
    frames = []
    ind = store.fetch_indicators(latest_only=False)       # 全日付
    if ind:
        buckets = {}
        for r in ind:
            init = "J" if str(r.get("source") or "").upper() == "J" else "Y"
            buckets.setdefault(init, []).append(r)
        for init in ("J", "Y"):
            if buckets.get(init):
                f = _ts_frame(buckets[init], init, start, end, qa=qa)
                if f is not None:
                    frames.append((f"{init}:指標", f))

    f = _ts_frame(store.fetch_prices(start=start, end=end), "Y", start, end, qa=qa)
    if f is not None:
        frames.append(("Y:株価", f))
    f = _ts_frame(store.fetch_margins(start=start, end=end), "Y", start, end, qa=qa)
    if f is not None:
        frames.append(("Y:信用", f))

    # 信用残高の制度/一般内訳（JPX・申込日付きで蓄積したもの）
    f = _ts_frame(store.fetch_margin_detail(start=start, end=end), "J", start, end, qa=qa)
    if f is not None:
        frames.append(("J:信用内訳", f))

    if not frames:
        job.log("warn", "時系列にできるデータがありません（株価・信用残・指標を先に取得してください）")
        return None

    master = None
    for tag, df in frames:
        if master is None:
            master = df.copy()
        else:
            master = _merge_keep(master, df, ["証券コード", "日付"], tag, qa)
        job.log("info", f"結合: {tag} ({len(df)} 行 / {len(df.columns) - 2} 列)")

    master = _dedup_keep_report(master, ["証券コード", "日付"], qa, "時系列マスター最終")
    master = master.sort_values(["証券コード", "日付"])

    head = ["証券コード", "日付"]
    attrs = store.stock_attrs(master["証券コード"].tolist())
    if attrs:
        for key in ("銘柄名", "市場区分", "33業種", "17業種", "規模区分"):
            col = master["証券コード"].map(lambda c: (attrs.get(c) or {}).get(key))
            if col.notna().any():
                master[key] = col
                head.append(key)

    master = _tidy_master(master, qa, job, "時系列マスター")
    master = master[_order_columns(list(master.columns), head)]
    _check_quality(master, qa, ["証券コード", "日付"])
    job.rows = len(master)
    job.log("success", f"時系列マスター：{master['証券コード'].nunique()} 銘柄 × "
                       f"{master['日付'].nunique()} 日 → {len(master)} 行 / {len(master.columns)} 列"
                       f"（品質レポート {len(qa.items)} 件）")
    return {"時系列マスター": master, "品質レポート": qa.frame()}


def _order_columns(cols, head):
    """head（証券コード・属性）を先頭に固定し、残りを頭文字優先度で並べる（JPX左・Yahoo右）。"""
    rest = [c for c in cols if c not in head]
    rest.sort(key=lambda c: INIT_PRIORITY.get(c.split("_", 1)[0], 5))  # 安定ソート
    return head + rest


# 信用残まとめ対象の一括DLシート（残高系を拾い、料率・対象銘柄・市況などは除く）
_MARGIN_SHEET = re.compile(r"信用|貸借|残高|取組|日々公表|margin|outstanding|publication|current", re.I)
_MARGIN_EXCLUDE = re.compile(r"料率|品貸|rate|対象銘柄|制限措置|市況|overview|規制|停止", re.I)


def build_margin(job, as_of=None):
    """すべての信用残情報を証券コードで1枚に横結合する。
      - Yahoo 週次信用残（margins・source Y）
      - JPX 制度/一般内訳（margin_detail・source J）
      - 日証金 貸借残・JPX 信用取引残高表・ODX 信用残（bulk_files の残高系シート）
    列は取得元の頭文字つき、JPX(J)・日証金(N)・ODX(O)・Yahoo(Y) の順に並べる。"""
    if as_of:
        job.log("info", f"基準日 {as_of} 時点の信用残まとめを作ります")
    qa = _QA()
    frames = []

    f = _db_frame(store.fetch_margins(end=as_of), "Y", "信用", qa=qa)        # Yahoo週次
    if f is not None:
        frames.append(("Y:信用残(週次)", f))
    f = _db_frame(store.fetch_margin_detail(end=as_of), "J", "信用内訳", qa=qa)  # JPX制度/一般
    if f is not None:
        frames.append(("J:制度/一般内訳", f))

    for rec in store.bulk_files_on(None):                             # 一括DLの残高系
        path, sheet, source = rec["path"], rec["sheet"], rec["source"]
        if not path or not os.path.exists(path):
            continue
        if not _MARGIN_SHEET.search(sheet) or _MARGIN_EXCLUDE.search(sheet):
            continue
        initial = _initial(source)
        try:
            cand = _read_bulk_file(path)
            for i, df in enumerate(cand):
                nd = _normalize_frame(df, initial, fetched_on=rec.get("fetched_on"), qa=qa)
                if nd is not None:
                    frames.append((f"{initial}:{sheet}#{i}", nd))
        except Exception as e:
            job.log("warn", f"{os.path.basename(path)} を読めませんでした: {e}")

    if not frames:
        job.log("warn", "信用残データがありません"
                        "（先に margin_history / jpx / taisyaku / odx を取得してください）")
        return None

    master = None
    for tag, df in frames:
        if master is None:
            master = df.copy()
        else:
            master = _merge_keep(master, df, ["証券コード"], tag, qa)
        job.log("info", f"結合: {tag} ({len(df)} 行 / {len(df.columns) - 1} 列)")

    master = _dedup_keep_report(master, ["証券コード"], qa, "信用残まとめ最終").sort_values("証券コード")
    head = ["証券コード"]
    attrs = store.stock_attrs(master["証券コード"].tolist())
    if attrs:
        for key in ("銘柄名", "市場区分", "33業種", "17業種", "規模区分"):
            col = master["証券コード"].map(lambda c: (attrs.get(c) or {}).get(key))
            if col.notna().any():
                master[key] = col
                head.append(key)
    master = master[_order_columns(list(master.columns), head)]
    _check_quality(master, qa, ["証券コード"])
    job.rows = len(master)
    job.log("success", f"信用残まとめ：{len(master)} 銘柄 / {len(master.columns)} 列"
                       f"（{len(frames)} 表を結合。J=JPX・N=日証金・O=ODX・Y=Yahoo。品質レポート {len(qa.items)} 件）")
    return {"信用残まとめ": master, "品質レポート": qa.frame()}


# PTSまとめ対象のソース（Japannext=P / ODX=O / JapanAlternativeX=X）
_PTS_SOURCES = {"pts", "odx", "jax"}


def build_pts(job, as_of=None):
    """各PTS（Japannext・ODX・JapanAlternativeX）の取得データを証券コードで1枚に横結合する。
    一括DL（bulk_files）に溜まっているPTS系シートを読み、頭文字つきで並べる（P/O/X）。"""
    qa = _QA()
    frames = []
    for rec in store.bulk_files_on(None):
        path, sheet, source = rec["path"], rec["sheet"], rec["source"]
        if source not in _PTS_SOURCES:
            continue
        if not path or not os.path.exists(path):
            continue
        initial = _initial(source)
        try:
            cand = _read_bulk_file(path)
            for i, df in enumerate(cand):
                nd = _normalize_frame(df, initial, fetched_on=rec.get("fetched_on"), qa=qa)
                if nd is not None:
                    frames.append((f"{initial}:{sheet}#{i}", nd))
        except Exception as e:
            job.log("warn", f"{os.path.basename(path)} を読めませんでした: {e}")

    if not frames:
        job.log("warn", "PTSデータがありません（先に pts / odx / jax を取得してください）")
        return None

    master = None
    for tag, df in frames:
        if master is None:
            master = df.copy()
        else:
            master = _merge_keep(master, df, ["証券コード"], tag, qa)
        job.log("info", f"結合: {tag} ({len(df)} 行 / {len(df.columns) - 1} 列)")

    master = _dedup_keep_report(master, ["証券コード"], qa, "PTSまとめ最終").sort_values("証券コード")
    head = ["証券コード"]
    attrs = store.stock_attrs(master["証券コード"].tolist())
    if attrs:
        for key in ("銘柄名", "市場区分", "33業種", "17業種", "規模区分"):
            col = master["証券コード"].map(lambda c: (attrs.get(c) or {}).get(key))
            if col.notna().any():
                master[key] = col
                head.append(key)
    _audit_price_limits(master, qa, job)
    master = _tidy_master(master, qa, job, "PTSまとめ")
    master = master[_order_columns(list(master.columns), head)]
    _check_quality(master, qa, ["証券コード"])
    job.rows = len(master)
    job.log("success", f"PTSまとめ：{len(master)} 銘柄 / {len(master.columns)} 列"
                       f"（{len(frames)} 表を結合。P=Japannext・O=ODX・X=JapanAlternativeX。品質レポート {len(qa.items)} 件）")
    return {"PTSまとめ": master, "品質レポート": qa.frame()}


def build_master(job, fetched_on=None, as_of=None):
    """fetched_on: 一括DL原本の取得日（省略で最新）/ as_of: DB側の基準日（省略で最新）"""
    qa = _QA()
    frames = []
    if as_of:
        job.log("info", f"基準日 {as_of} 時点のスナップショットを作ります")

    for rec in store.bulk_files_on(fetched_on):
        path, sheet, source = rec["path"], rec["sheet"], rec["source"]
        on = rec.get("fetched_on")
        if not path or not os.path.exists(path):
            continue
        initial = _initial(source)
        try:
            cand = _read_bulk_file(path)
            for i, df in enumerate(cand):
                nd = _normalize_frame(df, initial, fetched_on=on, qa=qa)
                if nd is not None:
                    frames.append((f"{initial}:{sheet}#{i}", nd))
        except Exception as e:
            job.log("warn", f"{os.path.basename(path)} を読めませんでした: {e}")

    frames += _from_db(as_of, qa)

    if not frames:
        job.log("warn", "結合できるデータがありません。先に一括DLか銘柄取得を行ってください")
        return None

    master = None
    for tag, df in frames:
        if master is None:
            master = df.copy()
        else:
            master = _merge_keep(master, df, ["証券コード"], tag, qa)
        job.log("info", f"結合: {tag} ({len(df)} 行 / {len(df.columns) - 1} 列)")

    master = _dedup_keep_report(master, ["証券コード"], qa, "マスター最終").sort_values("証券コード")

    # 証券コードの直後に銘柄属性（識別用。接頭辞は付けない）
    head = ["証券コード"]
    attrs = store.stock_attrs(master["証券コード"].tolist())
    if attrs:
        for key in ("銘柄名", "市場区分", "33業種", "17業種", "規模区分"):
            col = master["証券コード"].map(lambda c: (attrs.get(c) or {}).get(key))
            if col.notna().any():
                master[key] = col
                head.append(key)
        job.log("info", f"銘柄マスターから {len(attrs)} 件の属性を付与しました")

    master = _tidy_master(master, qa, job, "マスター")
    master = master[_order_columns(list(master.columns), head)]   # JPX左・Yahoo右に整列
    _check_quality(master, qa, ["証券コード"])
    job.rows = len(master)
    job.log("success", f"{len(frames)} 個の表を横結合 → {len(master)} 銘柄 / {len(master.columns)} 列"
                       f"（JPX=J を左、Yahoo=Y を右に配置。品質レポート {len(qa.items)} 件）")
    return {"マスター": master, "品質レポート": qa.frame()}
